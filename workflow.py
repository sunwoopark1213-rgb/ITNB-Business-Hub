"""Project workflows. All mutations run in the app's immediate transaction."""

from datetime import date, datetime
from io import BytesIO
import json
from collections import defaultdict
from itertools import islice
from flask import g, request, flash, redirect, send_file, url_for, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill, Font
from werkzeug.datastructures import MultiDict
import operations as ops
from forms import safe_zip, output

BULK = ("장비", "거래 원장", "매입 단가", "거래처", "계약", "프로젝트")


def setup(db):
    db.executescript("""
    create table if not exists dispatch(
    id integer primary key,pid integer not null,customer text,project text,items text,
    delivered text, billed text, due text, void integer default 0);
    create table if not exists receipts(
    id integer primary key,dispatch integer,received text,amount integer,reference text,unique(dispatch,reference));
    create table if not exists reversed_receipts(receipt integer primary key,actor text,stamp text default current_timestamp);
    create unique index if not exists current_dispatch on dispatch(pid) where void=0;
    """)


def balances(projects):
    out = {}
    for row in g.db.execute("select * from dispatch where void=0"):
        if row["pid"] not in projects:
            continue
        d = dict(row)
        d["items"] = json.loads(d["items"])
        d["net"] = sum(x["수량"] * x["판매가"] for x in d["items"])
        d["gross"] = d["net"] + (d["net"] + 5) // 10
        d["payments"] = list(
            g.db.execute(
                "select * from receipts where dispatch=? and id not in (select receipt from reversed_receipts) order by received,id",
                (d["id"],),
            )
        )
        d["left"] = d["gross"] - sum(x["amount"] for x in d["payments"])
        d["state"] = (
            "미청구"
            if not d["billed"]
            else (
                "입금 완료"
                if not d["left"]
                else "기한 경과" if d["due"] < date.today().isoformat() else "미수"
            )
        )
        out[d["pid"]] = d
    return out


def suggestions(rows):
    today = date.today()
    threshold = today.replace(
        year=today.year - 5,
        day=28 if (today.month, today.day) == (2, 29) else today.day,
    )
    for r in rows["계약"]:
        diff = (date.fromisoformat(r["종료일"]) - today).days
        if r["상태"] == "유효" and diff <= 90:
            yield (
                r["사업"],
                r["계약명"] + " 갱신",
                r["종료일"] + " 종료 · 갱신 의사 확인",
            )
    for r in rows["장비"]:
        if not r.get("교체완료") and r["설치일"] <= str(threshold):
            yield (
                r["사업"],
                r["모델·규격"] + " 교체 검토",
                r["설치일"] + " 설치 · 사용 상태 확인",
            )


def context(rows, opts, page, pid):
    projects = opts["project"]
    due = balances(projects) if g.ledger else {}
    customer = request.args.get("customer", "") if page == "거래처" else ""
    selected = {p["id"] for p in rows["프로젝트"] if p["고객사"] == customer}
    customer_rows = (
        {k: [r for r in v if r.get("사업") in selected] for k, v in rows.items()}
        if customer
        else {}
    )
    tips = list(suggestions(rows))
    changes = []
    if page == "매입 단가":
        groups = defaultdict(list)
        for r in rows["매입 단가"]:
            groups[(r["모델·규격"].casefold(), r["공급사"])].append(r)
        for group in groups.values():
            if len(group) > 1:
                a, b = sorted(group, key=lambda x: x["기준일"], reverse=True)[:2]
                changes.append((a, b, (a["매입가"] / b["매입가"] - 1) * 100))
    return dict(
        balances=due,
        customer=customer,
        selected=selected,
        customer_rows=customer_rows,
        customer_total=ops.finance(customer_rows)[0] if customer and g.ledger else {},
        suggestions=tips,
        changes=changes,
        bulk=page in BULK and (page != "거래처" or g.partner),
        lines=[x for x in rows["견적"] if x["사업"] == pid],
    )


def workbook(headers, rows):
    book = Workbook()
    s = book.active
    s.append(headers)
    for r in rows:
        s.append(r)
    for row in s:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if cell.row == 1:
                cell.font = Font(color="FFFFFF", bold=True)
                cell.fill = PatternFill("solid", fgColor="12685F")
                s.column_dimensions[cell.column_letter].width = 26
            elif type(cell.value) == int:
                cell.number_format = "#,##0"
    s.freeze_panes = "A2"
    return book


def xlsx(book, name):
    return send_file(output(book), as_attachment=True, download_name=name + ".xlsx")


def parse_table(raw, keys, opts):
    safe_zip(raw)
    b = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        sheet = b.active
        if (sheet.max_row or 0) > 201 or (sheet.max_column or 0) > 60:
            raise ValueError("첫 시트는 제목 포함 201행, 60열 이내로 정리하세요.")
        sheet.reset_dimensions()
        rows = sheet.iter_rows(max_col=60, max_row=202, values_only=True)
        header = [str(c).strip() for c in next(rows)]
        for k in keys:
            if header.count(k) != 1:
                raise ValueError(f"첫 줄에 {k} 열이 하나 있어야 합니다.")
        result = []
        for i, row in enumerate(rows, 2):
            if not any(v is not None for v in row):
                continue
            if i > 201:
                raise ValueError("한 번에 200행까지 등록할 수 있습니다.")
            entry = {}
            for k in keys:
                v = row[header.index(k)]
                if isinstance(v, datetime):
                    v = v.date()
                text = "" if v is None else str(v).strip()
                if text.startswith("=") or not text or len(text) > 128:
                    raise ValueError(
                        f"{i}행 {k} 값을 확인하세요. 수식은 값으로 붙여 넣으세요."
                    )
                if k == "사업":
                    ids = [
                        str(n) for n, label in opts["project"].items() if label == text
                    ]
                    if len(ids) != 1:
                        raise ValueError(
                            f"{i}행 사업은 양식의 사업 목록에서 정확히 복사하세요."
                        )
                    text = ids[0]
                entry[k] = text
            result.append([i, entry])
        if not result:
            raise ValueError("등록할 데이터가 없습니다.")
        return result
    finally:
        b.close()


def install(app, read, options, schema, save, insert):
    signer = URLSafeTimedSerializer(app.secret_key, salt="hub-excel-1")

    def project(pid):
        rows = read()
        p = next((r for r in rows["프로젝트"] if r["id"] == pid), None)
        if not p:
            abort(403)
        return rows, p

    def record(event, subject):
        ops.log(g.db, g.me["login"], event, subject)
        g.db.commit()

    @app.post("/clone/<int:pid>")
    def clone(pid):
        rows, p = project(pid)
        f = request.form
        try:
            name = f["name"].strip()
            target = f["customer"]
            info = MultiDict(
                dict(
                    사업명=name,
                    고객사=target,
                    담당계정=g.me["login"],
                    단계="영업",
                    예정일=f["date"],
                )
            )
            new = save("프로젝트", rows, info)
            if g.sales and f.get("items"):
                for r in reversed(rows["견적"]):
                    if r["사업"] == pid:
                        item = {key: r[key] for key in schema["견적"]}
                        item["사업"] = new
                        rid = insert(g.db, "견적", item)
                        ops.history(g.db, g.me["login"], rid, "견적 복제")
            record("프로젝트 복제", f"{pid} → {new}")
            flash("새 사업을 만들었습니다. 견적 단가와 예정일을 확인하세요.")
            return redirect(url_for("portal", pid=new))
        except ValueError as exc:
            g.db.rollback()
            flash(str(exc), "error")
            return redirect(url_for("portal", pid=pid))

    @app.route("/batch/<kind>", methods=["GET", "POST"])
    def batch(kind):
        if (
            kind not in BULK
            or kind not in g.menu
            or (kind == "거래처" and not g.partner)
        ):
            abort(403)
        rows = read()
        opts = options(rows)
        keys = list(schema[kind])
        if request.method == "GET":
            b = workbook(keys, [])
            b.active.title = "등록"
            for key, t in schema[kind].items():
                values = opts.get(t) if isinstance(t, str) else t
                if t == "project":
                    values = list(values.values())
                if values:
                    sheet = b.create_sheet(key + " 목록")
                    sheet.column_dimensions["A"].width = 55
                    for v in values:
                        sheet.append([v])
                        sheet.cell(sheet.max_row, 1).data_type = "s"
            return xlsx(b, "ITNB-" + kind)
        try:
            token = request.form.get("confirm")
            if token:
                who, category, inputs = signer.loads(token, max_age=600)
                if who != g.me["login"] or category != kind:
                    abort(403)
            else:
                inputs = parse_table(request.files["sheet"].read(), keys, opts)
            preview = []
            for i, d in inputs:
                try:
                    save(kind, rows, MultiDict(d))
                except ValueError as e:
                    raise ValueError(f"{i}행 · {e}") from e
                preview.append(
                    [opts["project"][int(d[k])] if k == "사업" else d[k] for k in keys]
                )
                rows = read()
            if token:
                record(kind + " 일괄 등록", len(inputs))
                flash(f"{len(inputs)}건을 저장했습니다.")
            else:
                g.db.rollback()
                return dict(
                    keys=keys,
                    preview=preview,
                    token=signer.dumps((g.me["login"], kind, inputs)),
                )
        except (ValueError, BadSignature, KeyError, StopIteration) as e:
            g.db.rollback()
            msg = (
                str(e)
                if isinstance(e, ValueError)
                else "자료나 미리보기 유효 시간(10분)을 확인하세요."
            )
            if not request.form.get("confirm"):
                return dict(error=msg), 400
            flash(msg, "error")
        except Exception:
            g.db.rollback()
            if not request.form.get("confirm"):
                return dict(error="열 수 있는 XLSX 파일인지 확인하세요."), 400
            flash("저장하지 못했습니다. 파일을 다시 확인하세요.", "error")
        return redirect(url_for("portal", page=kind))

    @app.post("/settle/<int:pid>")
    def settle(pid):
        if not g.ledger:
            abort(403)
        rows, p = project(pid)
        d = balances([pid]).get(pid)
        f = request.form
        action = f["action"]
        today = date.today()
        try:
            if action == "납품":
                if not g.sales:
                    abort(403)
                items = [r for r in rows["견적"] if r["사업"] == pid]
                if not items or d:
                    raise ValueError("납품 상태를 다시 확인하세요.")
                versions = ",".join(f'{x["id"]}.{x["version"]}' for x in items)
                if versions != f["versions"]:
                    raise ValueError("견적이 변경됐습니다. 다시 확인하세요.")
                lines = [
                    {k: r[k] for k in ("모델·규격", "수량", "판매가")} for r in items
                ]
                day = date.fromisoformat(f["day"])
                if day > today:
                    raise ValueError("납품일은 오늘까지 입력하세요.")
                g.db.execute(
                    "insert into dispatch(pid,customer,project,items,delivered) values(?,?,?,?,?)",
                    (pid, p["고객사"], p["사업명"], json.dumps(lines), str(day)),
                )
            elif not d or str(d["id"]) != f["doc"]:
                raise ValueError("기록이 변경됐습니다. 다시 확인하세요.")
            elif action == "청구" and not d["billed"]:
                day = date.fromisoformat(f["day"])
                deadline = date.fromisoformat(f["due"])
                if not d["delivered"] <= str(day) <= str(today) or deadline < day:
                    raise ValueError("납품일, 청구일, 입금 기한의 순서를 확인하세요.")
                g.db.execute(
                    "update dispatch set billed=?,due=? where id=?",
                    (str(day), str(deadline), d["id"]),
                )
            elif action == "입금" and d["billed"]:
                amount = int(f["amount"])
                ref = f["reference"].strip()
                if (
                    not 1 <= amount <= d["left"]
                    or not 1 <= len(ref) <= 80
                    or not d["billed"]
                    <= str(date.fromisoformat(f["day"]))
                    <= str(today)
                ):
                    raise ValueError("입금일, 입금번호 및 남은 금액을 확인하세요.")
                if not g.db.execute(
                    "insert or ignore into receipts(dispatch,received,amount,reference) values(?,?,?,?)",
                    (d["id"], f["day"], amount, ref),
                ).rowcount:
                    raise ValueError("이미 등록한 입금번호입니다.")
            elif action == "입금 취소":
                if not g.admin:
                    abort(403)
                payment = next(
                    (r for r in d["payments"] if str(r["id"]) == f["receipt"]), None
                )
                if not payment:
                    raise ValueError("이미 취소했거나 해당 청구 건의 입금이 아닙니다.")
                g.db.execute(
                    "insert into reversed_receipts(receipt,actor) values(?,?)",
                    (payment["id"], g.me["login"]),
                )
                ops.log(
                    g.db,
                    g.me["login"],
                    "입금 취소 상세",
                    f'{pid} / {payment["reference"]} / {payment["amount"]}원',
                )
            elif action == "취소" and not d["payments"]:
                g.db.execute("update dispatch set void=1 where id=?", (d["id"],))
            else:
                raise ValueError("진행 상태를 확인하세요.")
            record(action + " 등록", pid)
            flash(action + " 처리했습니다. 거래 원장 실적은 별도로 등록합니다.")
        except ValueError as exc:
            g.db.rollback()
            flash(str(exc), "error")
        return redirect(url_for("portal", pid=pid))

    @app.get("/paper/<int:pid>/<kind>")
    def paper(pid, kind):
        if not g.ledger:
            abort(403)
        project(pid)
        doc = balances([pid]).get(pid)
        if (
            not doc
            or kind not in ("납품서", "청구서")
            or (kind == "청구서" and not doc["billed"])
        ):
            abort(404)
        lines = [
            [x["모델·규격"], x["수량"], x["판매가"], x["수량"] * x["판매가"]]
            for x in doc["items"]
        ]
        b = workbook(
            ["ITNB " + kind, doc["customer"], doc["project"], doc["delivered"]],
            [
                ["품목", "수량", "단가", "공급가액"],
                *lines,
                ["공급가액", doc["net"]],
                ["부가세", doc["gross"] - doc["net"]],
                ["합계", doc["gross"]],
            ],
        )
        b.active.title = kind
        if kind == "청구서":
            b.active.append(["청구일", doc["billed"], "입금 기한", doc["due"]])
        record(kind + " 출력", pid)
        return xlsx(b, f"ITNB-{kind}-{doc['id']}")

    @app.post("/practice")
    def practice():
        if not app.config.get("DEMO") or not (g.sales and g.ledger):
            abort(403)
        rows = read()
        customer = "연습용 한빛은행"
        if customer not in options(rows)["고객사"]:
            insert(
                g.db,
                "거래처",
                dict(
                    회사명=customer, 구분="고객사", 담당자="가상 고객", 연락처="연습용"
                ),
            )
        count = g.db.execute("select coalesce(max(id),0)+1 from records").fetchone()[0]
        pid = insert(
            g.db,
            "프로젝트",
            dict(
                고객사=customer,
                사업명=f"실습 {count} · 서버 2대 납품",
                담당계정=g.me["login"],
                단계="견적",
                예정일=str(date.today()),
                실습=True,
            ),
        )
        insert(
            g.db,
            "견적",
            {
                "사업": pid,
                "모델·규격": "R760",
                "수량": 2,
                "매입가": 800000,
                "판매가": 1000000,
            },
        )
        record("실습 시작", pid)
        return redirect(url_for("portal", pid=pid))
