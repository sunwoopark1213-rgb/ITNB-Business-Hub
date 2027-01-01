"""Quote intake and local document drafts. Never evaluate uploaded formulas."""

from datetime import date
from io import BytesIO
import json
import sqlite3
from werkzeug.exceptions import HTTPException
from zipfile import ZipFile, ZIP_DEFLATED
from docx import Document
from flask import request, g, abort, flash, redirect, url_for, send_file
from itsdangerous import BadSignature
from openpyxl import load_workbook
from werkzeug.datastructures import MultiDict
import forms, documents, operations, workflow


def amount(v, where, maximum=10**15 - 1):
    try:
        n = forms.number(v)
        if n > maximum:
            raise ValueError
        return n
    except (ArithmeticError, ValueError):
        raise ValueError(
            f"{where} · 원 단위 정수를 확인하세요. 수식은 값으로 붙여 넣으세요."
        )


def label(v, where):
    if (
        not isinstance(v, str)
        or not 1 <= len(v.strip()) <= 128
        or v.strip().startswith("=")
        or any(ord(c) < 32 for c in v)
    ):
        raise ValueError(f"{where} · 빈칸이나 잘못된 문자가 있습니다.")
    return v.strip()


def read_quote(raw):
    forms.safe_zip(raw)
    book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    try:
        if len(book.sheetnames) != 1:
            raise ValueError("견적 시트 하나만 남겨 주세요.")
        sheet = book.active
        if (sheet.max_row or 0) > 112 or (sheet.max_column or 0) > 5:
            raise ValueError("표준 견적서 범위 A~E열과 품목 100행을 확인하세요.")
        sheet.reset_dimensions()
        rows = list(sheet.iter_rows(max_row=112, max_col=7, values_only=True))
        if any(v is not None for row in rows for v in row[5:]):
            raise ValueError("표준 양식 A~E열을 사용하세요.")
        offset = 1 if rows[0][0] == "ITNB   /   견적서" else 0
        if not offset and rows[0][0] != "ITNB   |   견적서":
            raise ValueError(
                "지원하지 않는 견적서입니다. 예제 양식에 값을 옮겨 주세요."
            )
        buyer, project = rows[1][:2] if offset else rows[0][1:3]
        if list(rows[1 + offset][:4]) != [
            "모델·규격",
            "수량",
            "판매 단가",
            "공급가액",
        ] or rows[1 + offset][4] not in (None, "매입가"):
            raise ValueError("견적서의 열 이름이나 순서가 다릅니다.")
        items = []
        totals = {}
        errors = []
        for i, row in enumerate(rows[2 + offset :], 3 + offset):
            key, q, s, v, cost = row[:5]
            if all(x is None for x in row):
                continue
            if key in ("공급가액", "부가세", "합계") and q is None and s is None:
                if key in totals or cost is not None:
                    raise ValueError(f"{i}행 · 합계 칸을 확인하세요.")
                totals[key] = amount(v, f"D{i}")
                continue
            if totals or len(items) >= 100:
                raise ValueError(f"{i}행 · 합계 아래 품목 또는 100행 초과")
            q = amount(q, f"B{i}", 10000)
            s = amount(s, f"C{i}", 10**10)
            if not q or not s:
                raise ValueError(f"{i}행 · 수량과 판매 단가는 1 이상이어야 합니다.")
            if amount(v, f"D{i}") != q * s:
                errors.append(f"D{i} 공급가액은 {q*s:,}원")
            if cost is not None and rows[1 + offset][4] != "매입가":
                raise ValueError("매입가는 E열 제목을 매입가로 지정하세요.")
            items.append(
                dict(
                    model=label(key, f"A{i}"),
                    qty=q,
                    sale=s,
                    cost=amount(cost, f"E{i}", 10**10) if cost is not None else None,
                )
            )
        if not items:
            raise ValueError("견적 품목이 없습니다.")
        net = sum(x["qty"] * x["sale"] for x in items)
        tax = (net + 5) // 10
        for k, n in [("공급가액", net), ("부가세", tax), ("합계", net + tax)]:
            if totals.get(k) != n:
                errors.append(f"{k} 기준 {n:,}원")
        if errors:
            raise ValueError(" · ".join(errors[:6]))
        return dict(
            customer=label(buyer, "고객사"),
            name=label(project, "사업명"),
            items=items,
            net=net,
            tax=tax,
            gross=net + tax,
        )
    finally:
        book.close()


def match_order(raw, draft):
    forms.safe_zip(raw)
    book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    try:
        sh = book["발주서"]
        if "수량" not in str(sh["G20"].value):
            raise ValueError("ITNB 발주서 양식을 확인하세요.")
        pending = list(draft["items"])
        total = 0
        for i in (21, 22):
            model, q, c, v = [sh[col + str(i)].value for col in "CGHK"]
            if all(x is None for x in (model, q, c, v)):
                continue
            n = amount(q, f"G{i}", 10000)
            price = amount(c, f"H{i}", 10**10)
            x = next(
                (
                    r
                    for r in pending
                    if (r["model"], r["qty"]) == (str(model).strip(), n)
                ),
                None,
            )
            if (
                not x
                or not price
                or price * n != amount(v, f"K{i}")
                or x["cost"] not in (None, price)
            ):
                raise ValueError(
                    f"발주서 {i}행 · 모델, 수량, 매입가 또는 공급가액이 맞지 않습니다."
                )
            pending.remove(x)
            x["cost"] = price
            total += price * n
        tax = (total + 5) // 10
        if pending or any(
            amount(sh[k].value, k) != v
            for k, v in [("D18", total), ("F18", tax), ("K18", total + tax)]
        ):
            raise ValueError("발주서 품목 누락 또는 공급가액·세액·합계 불일치")
        draft["matched"] = True
    finally:
        book.close()


def menu():
    groups = [
        ("홈", ["홈"]),
        ("문서 작업실", ["문서 작업실", "견적"]),
        ("거래 관리", ["프로젝트", "거래처", "계약", "영업 기회"]),
        ("대금 관리", ["거래 원장", "경영 현황"]),
        ("단가 비교", ["매입 단가"]),
        ("자료 검색", ["자료 검색"]),
        ("설정", ["계정", "운영 관리", "NAS 검색", "비밀번호"]),
    ]
    g.sections = {
        k: [x for x in pages if x in g.menu or x == "비밀번호"] for k, pages in groups
    }
    g.sections = {k: v for k, v in g.sections.items() if v}


def review(rows, options, save, signer):
    f = request.form
    try:
        if "confirm" in f:
            user, d = signer.loads(f["confirm"], max_age=900)
            if user != g.me["login"]:
                abort(403)
        else:
            file = request.files.get("quote")
            if not file or not file.filename.lower().endswith(".xlsx"):
                raise ValueError("Excel 견적서(.xlsx)를 선택하세요.")
            d = read_quote(file.read())
            order = request.files.get("order")
            if order:
                match_order(order.read(), d)
        g.review = d
        g.token = signer.dumps((g.me["login"], d))
        for i, x in enumerate(d["items"]):
            x["prices"] = sorted(
                [
                    p
                    for p in rows["매입 단가"]
                    if p["모델·규격"].casefold() == x["model"].casefold()
                ],
                key=lambda p: p["기준일"],
                reverse=True,
            )[:3]
            x["prior"] = next(
                (
                    p["판매가"]
                    for p in rows["견적"]
                    if p["모델·규격"].casefold() == x["model"].casefold()
                ),
                None,
            )
            x["input"] = f.get("cost" + str(i), x["cost"] or "")
        if "confirm" not in f:
            return
        if f.get("accept") != "on":
            raise ValueError("확인란을 체크하세요.")
        costs = []
        for i, x in enumerate(d["items"]):
            cost = amount(x["input"], f"{i+1}번째 매입가", 10**10)
            if not cost or (d.get("matched") and cost != x["cost"]):
                raise ValueError("매입가 또는 발주서 일치 여부를 확인하세요.")
            if cost > x["sale"] and not f.get("loss"):
                raise ValueError(
                    "역마진 품목이 있습니다. 매입가를 확인하고 역마진 승인에 체크하세요."
                )
            costs.append(cost)
        buyer = d["customer"]
        if buyer not in options(rows)["고객사"]:
            if not g.partner:
                raise ValueError("거래처 편집 담당자에게 고객사 등록을 요청하세요.")
            save(
                "거래처",
                rows,
                MultiDict(
                    dict(회사명=buyer, 구분="고객사", 담당자="미입력", 연락처="미입력")
                ),
            )
            rows["거래처"].append(dict(회사명=buyer, 구분="고객사"))
        pid = save(
            "프로젝트",
            rows,
            MultiDict(
                dict(
                    고객사=buyer,
                    사업명=d["name"],
                    단계="견적",
                    담당계정=g.me["login"],
                    예정일=f.get("due", ""),
                )
            ),
        )
        rows["프로젝트"].append(dict(id=pid, 고객사=buyer, 사업명=d["name"]))
        for x, cost in reversed(list(zip(d["items"], costs))):
            fields = {
                "사업": str(pid),
                "모델·규격": x["model"],
                "수량": str(x["qty"]),
                "판매가": str(x["sale"]),
                "매입가": str(cost),
            }
            rid = save("견적", rows, MultiDict(fields))
            rows["견적"].append(
                dict(id=rid, 사업=pid, 수량=x["qty"], 판매가=x["sale"], 매입가=cost)
            )
        operations.log(g.db, user, "견적서 확인 등록", pid)
        g.db.commit()
        flash("견적과 사업을 저장했습니다. 서류 초안을 내려받거나 납품을 진행하세요.")
        return redirect(url_for("portal", page="문서 작업실", pid=pid))
    except (HTTPException, sqlite3.OperationalError):
        raise
    except BadSignature:
        flash("검토 시간이 지났습니다. 원본을 다시 올리세요.", "error")
    except ValueError as e:
        flash(
            (
                str(e)
                if "quote" not in request.files or any(ord(c) > 127 for c in str(e))
                else "양식과 숫자 칸을 확인하세요."
            ),
            "error",
        )
    except Exception:
        flash("파일 또는 등록 내용을 확인하세요. 저장하지 않았습니다.", "error")
    g.db.rollback()
    # Failed writes should not appear in the review.
    return None


def draft_word(kind, p, items, gross, home):
    detail = "\n".join(f"{r['모델·규격']}  ×  {r['수량']}" for r in items)
    filename, fields = {
        "검수확인서 및 하자보증이행서약서": (
            "ITNB_accept.docx",
            [
                (2, 1, p["사업명"]),
                (4, 1, f"{gross:,}원"),
                (5, 1, detail),
                (9, 1, "[보증기간 확인]"),
            ],
        ),
        "대금청구서": (
            "ITNB_bill.docx",
            [(0, 1, p["사업명"]), (2, 1, f"{gross:,}원"), (3, 1, f"{gross:,}원")],
        ),
        "DB생명 검수확인서": (
            "DB_acceptance.docx",
            [
                (3, 1, p["사업명"]),
                (8, 1, detail),
                (8, 3, str(sum(x["수량"] for x in items))),
            ],
        ),
        "하나은행 검수요청서": (
            "Hana_accept.docx",
            [(0, 1, p["사업명"]), (1, 1, f"{gross:,}원"), (1, 4, f"{gross:,}원")],
        ),
    }[kind]
    template = home / filename
    if template.is_file():
        d = Document(template)
        for i, j, v in fields:
            d.tables[0].cell(i, j).text = v
    else:
        d = Document()
        d.add_heading(kind, 0)
        t = d.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for key, value in [
            ("고객사", p["고객사"]),
            ("사업명", p["사업명"]),
            ("품목 및 수량", detail),
            ("견적 총액 (부가세 포함)", f"{gross:,}원"),
        ]:
            left, right = t.add_row().cells
            left.text = key
            right.text = value
        if kind == "대금청구서":
            d.add_paragraph(
                f"청구 예정액  {gross:,}원\n청구일  [확인 필요]     입금 기한  [확인 필요]\n입금 계좌  [확인 필요]"
            )
        else:
            d.add_paragraph(
                "검수일  [확인 필요]     검수 결과  [확인 필요]\n검수 담당자  __________________"
            )
            d.add_paragraph(
                "하자보증 기간 및 조건  [계약 확인 후 기재]\n당사는 계약서에서 정한 하자보수 의무를 이행할 것을 서약합니다."
            )
        d.add_paragraph("업체명  아이티앤비㈜     담당자  __________________")
    d.sections[0].header.paragraphs[0].add_run(
        "  내부 검토용 초안 · 견적 전액 기준 · 서명 전 계약 조건 확인"
    )
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


def required_docs(p):
    docs = [
        "견적서",
        "발주서",
        "납품서",
        "검수확인서 및 하자보증이행서약서",
        "대금청구서",
    ]
    for brand, name in [
        ("DB생명", "DB생명 검수확인서"),
        ("하나은행", "하나은행 검수요청서"),
    ]:
        if brand.casefold() in p["고객사"].replace(" ", "").casefold():
            docs.append(name)
    return docs


def revision(items):
    return ",".join(f"{x['id']}.{x['version']}" for x in items)


def checklist(project, rows):
    if not project or not g.sales:
        return {}
    items = [x for x in rows["견적"] if x["사업"] == project["id"]]
    state = project.get("서류확인", {})
    return dict(
        required=required_docs(project),
        checked=state.get("done", []) if state.get("rev") == revision(items) else [],
        rev=revision(items),
    )


def hanbit(template, items):
    d = Document(template)
    t = d.tables[3]
    if len(items) > 9 or "공급가액" not in t.cell(0, 6).text:
        raise ValueError
    net = 0
    qty = 0
    for i, x in enumerate(items, 1):
        subtotal = x["수량"] * x["매입가"]
        tax = (net + subtotal + 5) // 10 - (net + 5) // 10
        net += subtotal
        qty += x["수량"]
        for col, v in [
            (2, x["모델·규격"]),
            (4, x["수량"]),
            (5, x["매입가"]),
            (6, subtotal),
            (7, tax),
        ]:
            t.cell(i, col).text = str(v)
    for col, v in [(4, qty), (6, net), (7, (net + 5) // 10)]:
        t.cell(10, col).text = str(v)
    d.sections[0].header.paragraphs[0].add_run("내부 검토용 초안 · 발주 조건 확인")
    b = BytesIO()
    d.save(b)
    return b.getvalue()


def package(p, items, supplier, home):
    net = sum(r["수량"] * r["판매가"] for r in items)
    gross = net + (net + 5) // 10
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as zip:
        zip.writestr("고객용/견적서.xlsx", documents.quotation(p, items).getvalue())
        for kind, key in [("발주서", "매입가"), ("납품서", "판매가")]:
            vals = [
                [x["모델·규격"], x["수량"], x[key], x["수량"] * x[key]] for x in items
            ]
            total = sum(x[3] for x in vals)
            vat = (total + 5) // 10
            target = supplier or "[공급사 확인]" if key == "매입가" else p["고객사"]
            book = workflow.workbook(
                [kind + " 초안", target, p["사업명"], "견적 전량 기준"],
                [
                    ["모델·규격", "수량", "단가", "공급가액"],
                    *vals,
                    ["공급가액", total],
                    ["부가세", vat],
                    ["합계", total + vat],
                ],
            )
            folder = "내부용_원가포함" if key == "매입가" else "검토용"
            zip.writestr(f"{folder}/{kind}_초안.xlsx", forms.output(book).getvalue())
        if supplier and len(items) <= 2 and (home / "ITNB_order.xlsx").is_file():
            zip.writestr(
                "내부용_원가포함/ITNB_발주서_초안.xlsx",
                forms.order(home / "ITNB_order.xlsx", items, supplier).getvalue(),
            )
        if (
            "한빛테크놀로지" in supplier.replace(" ", "")
            and (home / "Hanbit_order.docx").is_file()
            and len(items) <= 9
        ):
            zip.writestr(
                "내부용_원가포함/한빛_발주서_초안.docx",
                hanbit(home / "Hanbit_order.docx", items),
            )
        kinds = required_docs(p)[3:]
        for kind in kinds:
            zip.writestr(
                "검토용/" + kind + "_초안.docx", draft_word(kind, p, items, gross, home)
            )
        zip.writestr(
            "먼저 읽어주세요.txt",
            "전체 ZIP에는 매입 원가가 들어 있습니다. 고객에게 보내지 마세요.\n검토용 문서는 견적 전량 초안입니다. 실제 납품서와 청구서는 사업 진행에서 회차별로 발급하세요.\n계약 금액, 날짜, 보증 조건, 계좌, 담당자, 서명과 기존 양식에 남은 예시 문구를 검토하세요.",
        )
    output.seek(0)
    return output


def install(app, read, home):
    @app.get("/studio/sample")
    def sample():
        if not g.sales:
            abort(403)
        b = workflow.workbook(
            ["ITNB   |   견적서", "연습용 한빛은행", "영업점 서버 교체"],
            [
                ["모델·규격", "수량", "판매 단가", "공급가액", "매입가"],
                ["R760", 2, 1000000, 2000000, 800000],
                ["공급가액", None, None, 2000000],
                ["부가세", None, None, 200000],
                ["합계", None, None, 2200000],
            ],
        )
        b.active.title = "견적서"
        return workflow.xlsx(b, "ITNB-내부등록용-원가포함")

    @app.post("/studio/<int:pid>/check")
    def check(pid):
        if not g.sales:
            abort(403)
        rows = read()
        p = next((r for r in rows["프로젝트"] if r["id"] == pid), None)
        if not p:
            abort(403)
        status = checklist(p, rows)
        done = request.form.getlist("done")
        if not set(done) <= set(status["required"]):
            abort(400)
        if (
            not status["rev"]
            or status["rev"] != request.form.get("rev")
            or str(p["version"]) != request.form.get("version")
        ):
            flash("견적 또는 사업 정보가 달라졌습니다. 다시 확인하세요.", "error")
        else:
            payload = {k: v for k, v in p.items() if k not in ("version", "id")}
            payload["서류확인"] = dict(done=done, rev=status["rev"])
            g.db.execute(
                "update records set payload=?,version=version+1 where id=?",
                (json.dumps(payload, ensure_ascii=False), pid),
            )
            operations.history(g.db, g.me["login"], pid, "서류 확인")
            operations.log(g.db, g.me["login"], "서류 확인", pid)
            g.db.commit()
            flash("서류 확인 상태를 저장했습니다.")
        return redirect(url_for("portal", page="문서 작업실", pid=pid))

    @app.post("/studio/<int:pid>/bundle")
    def bundle(pid):
        if not g.sales:
            abort(403)
        rows = read()
        p = next((x for x in rows["프로젝트"] if x["id"] == pid), None)
        if not p:
            abort(403)
        items = [x for x in rows["견적"] if x["사업"] == pid]
        supplier = request.form.get("supplier", "")
        if supplier and not any(
            x["회사명"] == supplier and x["구분"] == "공급사" for x in rows["거래처"]
        ):
            abort(400)
        if not items or request.form.get("versions") != ",".join(
            f"{x['id']}.{x['version']}" for x in items
        ):
            flash("견적 품목이 변경됐습니다. 다시 확인하세요.", "error")
        else:
            g.db.rollback()
            try:
                data = package(p, items, supplier, home)
            except Exception:
                app.logger.exception("Template error")
                flash("설치한 Word 또는 Excel 양식 구조를 확인하세요.", "error")
            else:
                operations.log(g.db, g.me["login"], "서류 초안 출력", pid)
                g.db.commit()
                return send_file(
                    data,
                    as_attachment=True,
                    download_name=f"ITNB-{pid}-내부용-원가포함.zip",
                    mimetype="application/zip",
                )
        return redirect(url_for("portal", page="문서 작업실", pid=pid))
