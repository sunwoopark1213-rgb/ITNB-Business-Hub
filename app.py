import studio
from itsdangerous import URLSafeTimedSerializer
import storage, subprocess
import workflow
import operations as ops
import time
import os, secrets, sqlite3, json, webbrowser
from datetime import date, timedelta
from pathlib import Path
from flask import (
    Flask,
    request,
    session,
    redirect,
    render_template,
    g,
    abort,
    send_file,
    flash,
)
from werkzeug.security import generate_password_hash, check_password_hash
from documents import quotation, compare, Archive
from hub import extract, LIMIT, ROOT

app = Flask(__name__, template_folder=".", static_folder=None)
demo = os.getenv("HUB_DEMO") == "1"
home = Path(os.getenv("HUB_HOME", Path.home() / ".itnb-hub"))
home.mkdir(exist_ok=True, parents=True)
app.config.update(
    SECRET_KEY=secrets.token_hex(32),
    SESSION_COOKIE_NAME="hub_demo" if demo else "hub",
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_REFRESH_EACH_REQUEST=False,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=LIMIT + 65536,
    TRUSTED_HOSTS=["127.0.0.1"],
)
# Optional TLS termination on the same machine. Do not trust client proxy headers.
public_host = os.getenv("HUB_HTTPS_HOST", "").strip()
if public_host:
    import re

    if demo or not re.fullmatch(r"[a-zA-Z0-9][A-Za-z0-9.-]*[A-Za-z0-9]", public_host):
        raise RuntimeError(
            "일반 모드에서 포트와 경로를 제외한 내부 서버 도메인을 지정하세요."
        )
    app.config.update(
        TRUSTED_HOSTS=[public_host],
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_NAME="__Host-hub",
        SESSION_COOKIE_PATH="/",
    )
archive = Archive(None if demo else os.getenv("HUB_NAS"))
dbfile = home / ("demo.db" if demo else "server.pg" if storage.dsn else "hub.db")
roles = ["관리자", "대표이사", "영업", "직원"]
positions = (
    "프로 매니저 주임 대리 과장 차장 부장 이사 상무 전무 부사장 사장 대표이사".split()
)
schema = {
    "거래처": {
        "회사명": "text",
        "구분": ["고객사", "공급사"],
        "담당자": "text",
        "연락처": "text",
    },
    "프로젝트": {
        "사업명": "text",
        "고객사": "고객사",
        "담당계정": "계정",
        "단계": ["영업", "견적", "수주", "납품", "완료", "보류"],
        "예정일": "date",
    },
    "장비": {
        "사업": "project",
        "모델·규격": "text",
        "시리얼": "text",
        "설치위치": "text",
        "설치일": "date",
    },
    "계약": {
        "사업": "project",
        "계약명": "text",
        "개시일": "date",
        "종료일": "date",
        "상태": ["유효", "갱신완료", "종료"],
    },
    "영업 기회": {
        "사업": "project",
        "제안명": "text",
        "다음활동": "text",
        "예정일": "date",
        "상태": ["검토", "제안", "성공", "종료"],
    },
    "매입 단가": {
        "공급사": "공급사",
        "모델·규격": "text",
        "매입가": "money",
        "기준일": "date",
    },
    "견적": {
        "사업": "project",
        "모델·규격": "text",
        "수량": "qty",
        "매입가": "money",
        "판매가": "money",
    },
    "거래 원장": {
        "사업": "project",
        "유형": ["매출", "매입", "비용"],
        "내역": "text",
        "수량": "qty",
        "단가": "money",
        "거래일": "date",
        "증빙번호": "text",
    },
    "계정": {
        "아이디": "text",
        "이름": "text",
        "직급": positions,
        "권한": roles,
        "비밀번호": "password",
    },
}


def connect():
    if storage.dsn:
        return storage.connect()
    db = sqlite3.connect(dbfile, timeout=4)
    db.row_factory = sqlite3.Row
    return db


def insert(db, k, d):
    return db.execute(
        "insert into records(kind,payload) values(?,?) returning id",
        (k, json.dumps(d, ensure_ascii=False)),
    ).fetchone()[0]


def init():
    if not storage.dsn and dbfile.exists() and dbfile.stat().st_size:
        try:
            ops.backup(dbfile, True)
        except OSError:
            app.logger.exception("Startup backup failure")
            ops.last_failure = str(date.today())
    with connect() as db:
        db.executescript(
            """create table if not exists users(login text primary key,name text,pos text,role text,pw text,active integer default 1);
        create table if not exists records(id integer primary key,kind text,payload text,version integer default 1,deleted integer default 0);"""
        )
        ops.upgrade(db)
        workflow.setup(db)
        if demo and not db.execute("select 1 from users").fetchone():
            db.execute(
                "insert into users values(?,?,?,?,?,1)",
                ("demo", "체험 계정", "프로", "관리자", generate_password_hash("demo")),
            )

            def seed(k, *vals):
                return insert(db, k, dict(zip(schema[k], vals)))

            def day(n):
                return str(date.today() + timedelta(days=n))

            for name, price in [("예시유통", 5000000), ("테스트컴", 4850000)]:
                seed("거래처", name, "공급사", "가상 담당", "내선 100")
                seed("매입 단가", name, "R760", price, day(-5))
            for i, name in enumerate(["한솔금융", "다온보험", "새봄물류"]):
                seed("거래처", name, "고객사", "가상 담당", "내선 101")
                pid = seed(
                    "프로젝트",
                    ["서버 증설", "백업센터 구축", "가상화 전환"][i],
                    name,
                    "demo",
                    ["견적", "수주", "납품"][i],
                    day(i * 12 + 3),
                )
                seed("장비", pid, "R760", f"TEST-{i}", "전산실", day(-300))
                seed("계약", pid, "서버 유지보수", day(-300), day(i * 35 + 8), "유효")
                seed("영업 기회", pid, "계약 연장", "고객 미팅", day(i + 1), "검토")
                seed("견적", pid, "R760", i + 2, 4850000, 6200000)
                seed("견적", pid, "메모리 64GB", 4, 150000, 220000)
                if i:
                    seed(
                        "거래 원장",
                        pid,
                        "매입",
                        "서버",
                        i + 2,
                        4850000,
                        day(-i * 20),
                        f"TEST-B{i}",
                    )
                    seed(
                        "거래 원장",
                        pid,
                        "매출",
                        "서버",
                        i + 2,
                        6200000,
                        day(-i * 20),
                        f"TEST-S{i}",
                    )
                    seed(
                        "거래 원장",
                        pid,
                        "비용",
                        "운송",
                        1,
                        180000,
                        day(-i * 20),
                        f"TEST-F{i}",
                    )
    if public_host:
        with connect() as guard:
            if not guard.execute(
                "select 1 from users where role in ('관리자','대표이사') and active=1"
            ).fetchone():
                raise RuntimeError("로컬에서 최초 관리자를 등록하세요.")
    archive.start()


@app.get("/healthz")
def health():
    g.db.execute("select 1 from users limit 1").fetchone()
    return ("degraded", 503) if ops.last_failure else ("ok", 200)


@app.errorhandler(sqlite3.OperationalError)
def unavailable(error):
    app.logger.exception("DB unavailable")
    return (
        '<meta charset="utf-8"><h2>저장소가 응답하지 않습니다.</h2><p>뒤로 돌아가 처리 내역을 먼저 확인하세요. 저장되지 않았다면 잠시 후 다시 시도하세요.</p>',
        503,
        {"Retry-After": "5"},
    )


@app.before_request
def before():
    if public_host and (
        not request.is_secure or request.host.lower() != public_host.lower()
    ):
        abort(403)
    if request.method == "POST" and request.headers.get(
        "Origin"
    ) != request.host_url.rstrip("/"):
        abort(403)
    g.db = connect()
    if request.path == "/healthz" and request.method in ("GET", "HEAD"):
        return
    if request.method == "POST" and not request.path.startswith("/read/"):
        for attempt in range(2):
            try:
                g.db.execute("begin immediate")
                break
            except sqlite3.OperationalError as exc:
                g.db.rollback()
                if attempt or not (
                    "locked" in str(exc)
                    or getattr(exc.__cause__, "sqlstate", None) == "55P03"
                ):
                    raise
                time.sleep(0.1)
    g.me = g.db.execute(
        "select * from users where active=1 and login=?", (session.get("user"),)
    ).fetchone()
    if request.path in ("/login", "/portal.css", "/portal.js"):
        return
    auth = g.db.execute(
        "select * from auth where login=?", (session.get("user"),)
    ).fetchone()
    if not g.me or session.get("epoch") != (auth["epoch"] if auth else 0):
        return redirect("/login")
    if (auth and auth["reset"]) and request.path not in ("/password", "/logout"):
        return redirect("/password")
    g.admin = g.me["role"] in roles[:2]
    rights = json.loads(auth["access"]) if auth else {}
    g.sales = g.admin or rights.get("sales", g.me["role"] == "영업")
    g.ledger = g.admin or rights.get("ledger", g.me["role"] == "영업")
    g.partner = g.admin or rights.get("partner", g.sales)
    g.menu = ["홈", "거래처", "프로젝트", "장비", "계약", "영업 기회", "자료 검색"]
    if g.sales:
        g.menu += ["매입 단가", "견적", "문서 작업실"]
    if g.ledger:
        g.menu += ["거래 원장"]
    if g.admin:
        g.menu += ["경영 현황", "계정", "운영 관리"] + (
            ["NAS 검색"] if archive.folder else []
        )

    studio.menu()


@app.teardown_request
def close(error):
    if "db" in g:
        g.db.close()


@app.after_request
def headers(r):
    if (
        request.headers.get("X-Hub-Form") == "1"
        and r.status_code == 302
        and r.location.startswith("/")
    ):
        r = app.json.response(dict(next=r.location))
    r.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }
    )
    r.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'",
        }
    )
    return r


@app.route("/login", methods=["GET", "POST"])
def login():

    first = not g.db.execute("select 1 from users").fetchone()
    if request.method == "POST":
        name = request.form.get("login", "").strip()
        pw = request.form.get("password", "")
        g.db.execute("delete from attempts where ts<?", (int(time.time()) - 300,))
        if (
            g.db.execute(
                "select count(*) from attempts where login=?", (name,)
            ).fetchone()[0]
            >= 6
        ):
            flash("로그인 시도가 많습니다. 5분 후 다시 시도하세요.", "error")
            return (
                render_template("portal.html", first=first, demo=demo, page="로그인"),
                429,
            )
        if first and not public_host and 1 <= len(name) <= 50 and 12 <= len(pw) <= 128:
            g.db.execute(
                "insert into users values(?,?,?,?,?,1)",
                (name, name, "관리자", "관리자", generate_password_hash(pw)),
            )
        u = g.db.execute(
            "select pw from users where active=1 and login=?", (name,)
        ).fetchone()
        if u and check_password_hash(u[0], pw):
            session.clear()
            session.permanent = True
            session["user"] = name
            g.db.execute("insert or ignore into auth(login) values(?)", (name,))
            session["epoch"] = g.db.execute(
                "select epoch from auth where login=?", (name,)
            ).fetchone()[0]
            g.db.execute("delete from attempts where login=?", (name,))
            ops.log(g.db, name, "로그인")
            g.db.commit()
            return redirect("/")
        g.db.execute("insert into attempts values(?,?)", (name[:128], int(time.time())))
        ops.log(g.db, name[:128], "로그인 실패")
        g.db.commit()
        flash(
            "아이디와 비밀번호를 확인하세요. 최초 비밀번호는 12~128자입니다.", "error"
        )
    return render_template("portal.html", first=first, demo=demo, page="로그인")


@app.post("/logout")
def logout():
    ops.log(g.db, g.me["login"], "로그아웃")
    g.db.commit()
    session.clear()
    return redirect("/login")


@app.get("/<file>")
def asset(file):
    if file not in ("portal.css", "portal.js", "hub.css", "hub.js"):
        abort(404)
    return send_file(ROOT / file)


@app.get("/search")
def search():
    return (
        (ROOT / "index.html")
        .read_text(encoding="utf8")
        .replace('lang="ko"', 'lang="ko" data-parser="on"')
        .replace("connect-src 'none'", "connect-src 'self'")
        .replace("로컬 전용", "사내 서버" if public_host else "로컬 전용")
        .replace("<header>", '<header><a href="/">← 홈</a>　')
    )


@app.post("/read/<kind>")
def parse(kind):
    if kind not in ("docx", "xlsx", "pdf"):
        abort(404)
    try:
        return extract(request.get_data(), kind)
    except Exception:
        abort(422)


def data(kind=None, home_only=False):
    rows = {k: [] for k in schema}
    sql = "select * from records where deleted=0"
    if home_only:
        sql += " and kind not in ('거래처','매입 단가')"
        field = (
            "payload::json->>'구분'"
            if storage.dsn
            else "json_extract(payload,'$.구분')"
        )
        customer = g.db.execute(
            "select payload from records where deleted=0 and kind='거래처' and "
            + field
            + "='고객사' limit 1"
        ).fetchone()
        if customer:
            rows["거래처"].append(json.loads(customer[0]))
    if kind:
        sql += " and kind=?"
    for r in g.db.execute(sql + " order by id desc", (kind,) if kind else ()):
        rows[r["kind"]].append(
            dict(json.loads(r["payload"]), id=r["id"], version=r["version"])
        )
    rows["계정"] = [
        dict(zip(["아이디", "이름", "직급", "권한", "활성"], r))
        for r in g.db.execute("select login,name,pos,role,active from users")
    ]
    return rows


def visible(rows):
    if not g.admin:
        rows["프로젝트"] = [
            p for p in rows["프로젝트"] if p["담당계정"] == g.me["login"]
        ]
        ids = {p["id"] for p in rows["프로젝트"]}
        for k in rows:
            rows[k] = [x for x in rows[k] if x.get("사업") in ids or "사업" not in x]
    return rows


def options(rows):
    opts = {
        t: [x["회사명"] for x in rows["거래처"] if x["구분"] == t]
        for t in ("고객사", "공급사")
    }
    opts["계정"] = [
        x["아이디"]
        for x in rows["계정"]
        if x["활성"] and (g.admin or x["아이디"] == g.me["login"])
    ]
    opts["project"] = {
        p["id"]: p["고객사"] + " · " + p["사업명"] for p in rows["프로젝트"]
    }
    return opts


def save(k, rows, fields=None):
    f = fields if fields is not None else request.form
    opts = options(rows)
    d = {}
    for label, t in schema[k].items():
        v = f.get(label, "").strip() if t != "password" else f.get(label, "")
        if not v or len(v) > 128 or any(ord(c) < 32 for c in v):
            raise ValueError(label + " 입력을 확인하세요.")
        if t in ("qty", "money", "project"):
            if not v.isdecimal() or not 1 <= int(v) <= (
                10000 if t == "qty" else 10**10
            ):
                raise ValueError(label + " 숫자 범위를 확인하세요.")
            v = int(v)
        if t == "date":
            v = date.fromisoformat(v).isoformat()
        allowed = t if isinstance(t, list) else opts.get(t)
        if allowed is not None and v not in allowed:
            raise ValueError(label + " 선택을 확인하세요.")
        d[label] = v
    if k == "계정":
        if len(d["아이디"]) > 50:
            raise ValueError("아이디는 최대 50자입니다.")
        if len(d["비밀번호"]) < 12:
            raise ValueError("비밀번호는 12자 이상 입력하세요.")
        g.db.execute(
            "insert into users values(?,?,?,?,?,1)",
            (
                d["아이디"],
                d["이름"],
                d["직급"],
                d["권한"],
                generate_password_hash(d["비밀번호"]),
            ),
        )
        return
    rid = int(f.get("id") or 0)
    old = next((x for x in rows[k] if x["id"] == rid), None)
    if (
        old
        and k == "거래 원장"
        and g.db.execute("select 1 from entries where record=?", (rid,)).fetchone()
        and d["유형"] != old["유형"]
    ):
        raise ValueError("견적 연동 전표의 유형은 바꿀 수 없습니다.")
    if rid and not old:
        abort(403)
    if k == "견적" and workflow.frozen(d["사업"]):
        raise ValueError(
            "납품 확정된 견적입니다. 변경은 사업을 복제하거나 납품을 취소한 뒤 진행하세요."
        )
    if k == "거래 원장" and d["유형"] == "매출":
        workflow.limit_sales(rows, d["사업"], d["단가"] * d["수량"], rid)
    if k == "견적":
        extra = str(f.get("추가비용", (old or {}).get("추가비용", 0)) or "0").strip()
        if not extra.isdecimal() or len(extra) > 11 or int(extra) > 10**10:
            raise ValueError("추가 비용은 0~100억 원 사이 정수로 입력하세요.")
        d["추가비용"] = int(extra)
        quote = [x for x in rows[k] if x["사업"] == d["사업"] and x["id"] != rid] + [d]
        for price in ("판매가", "매입가"):
            net = sum(x["수량"] * x[price] for x in quote)
            if net + (net + 5) // 10 >= 10**15:
                raise ValueError(
                    "부가세 포함 견적 총액이 Excel 15자리 범위를 초과합니다."
                )
    if old and k == "프로젝트":
        if old.get("서류확인") and all(old[k] == d[k] for k in ["사업명", "고객사"]):
            d["서류확인"] = old["서류확인"]
        if old.get("실습"):
            d["실습"] = True
        if (
            old["고객사"] != d["고객사"]
            and g.db.execute(
                "select 1 from dispatch where pid=? and void=0", (rid,)
            ).fetchone()
        ):
            raise ValueError("납품된 프로젝트의 고객사는 바꿀 수 없습니다.")
    if old and "사업" in d and old["사업"] != d["사업"]:
        raise ValueError("기존 기록의 사업은 변경할 수 없습니다.")
    if (
        old
        and k == "계약"
        and any(x.get("이전번호") == rid for x in rows[k])
        and d["상태"] != "갱신완료"
    ):
        raise ValueError("후속 계약이 있습니다. 갱신완료 상태를 유지하세요.")
    if k in ("계약", "장비"):
        previous = int(f.get("previous") or 0)
        if old:
            d.update({key: old[key] for key in ("이전번호", "교체완료") if key in old})
        elif previous:
            prior = next(
                (x for x in rows[k] if x["id"] == previous and x["사업"] == d["사업"]),
                None,
            )
            if not prior:
                abort(403)
            prior = prior.copy()
            prior.pop("id")
            version = prior.pop("version")
            if version != int(f["version"]):
                raise ValueError("원본 변경을 확인하세요.")
            if k == "계약":
                if (
                    prior["상태"] == "갱신완료"
                    or d["개시일"] <= prior["종료일"]
                    or d["상태"] != "유효"
                ):
                    raise ValueError(
                        "기존 종료일 이후 시작하는 유효 계약을 등록하세요."
                    )
                prior["상태"] = "갱신완료"
            else:
                if prior.get("교체완료") or d["설치일"] < prior["설치일"]:
                    raise ValueError("교체 여부와 설치일을 확인하세요.")
                prior["교체완료"] = True
            d["이전번호"] = previous
            ops.history(g.db, g.me["login"], previous, "기존")
            g.db.execute(
                "update records set payload=?,version=version+1 where id=?",
                (json.dumps(prior), previous),
            )
            ops.history(
                g.db, g.me["login"], previous, "갱신" if k == "계약" else "교체"
            )
    if k == "거래 원장":
        if d["거래일"] > date.today().isoformat():
            raise ValueError("실적은 오늘까지의 거래만 등록하세요.")
        if any(
            x["id"] != rid
            and all(x[key] == d[key] for key in ("사업", "증빙번호", "유형", "내역"))
            for x in rows[k]
        ):
            raise ValueError("같은 증빙과 내역이 이미 등록되어 있습니다.")
    if k == "거래처" and old and any(old[a] != d[a] for a in ("회사명", "구분")):
        raise ValueError("연결된 회사명과 구분은 변경할 수 없습니다.")
    if k == "계약" and d["종료일"] < d["개시일"]:
        raise ValueError("종료일이 개시일보다 빠릅니다.")
    unique = {
        "거래처": ["회사명", "구분"],
        "장비": ["시리얼"],
        "프로젝트": ["사업명", "고객사"],
        "매입 단가": ["모델·규격", "공급사", "기준일"],
    }.get(k)
    if unique and any(
        x["id"] != rid and all(x[a].casefold() == d[a].casefold() for a in unique)
        for x in (rows[k] if g.admin else data(k)[k])
    ):
        raise ValueError("이미 등록된 내역입니다.")
    if rid:
        if old["version"] == 1:
            ops.history(g.db, g.me["login"], rid, "변경 전")
        if not g.db.execute(
            "update records set payload=?, version=version+1 where id=? and version=?",
            (json.dumps(d), rid, f.get("version")),
        ).rowcount:
            raise ValueError("자료가 변경됐습니다. 다시 열어 주세요.")
    else:
        rid = insert(g.db, k, d)
    ops.history(g.db, g.me["login"], rid, "수정" if old else "등록")
    return rid


@app.route("/", methods=["GET", "POST"])
def portal():
    page = request.args.get("page", "홈")
    if page not in g.menu or page == "자료 검색":
        abort(403)
    rows = visible(
        data(
            home_only=page == "홈"
            and not request.args.get("pid")
            and request.method == "GET"
        )
    )
    opts = options(rows)
    pid = request.args.get("pid", type=int)
    if pid and pid not in opts["project"]:
        abort(403)
    project = next((x for x in rows["프로젝트"] if x["id"] == pid), None)
    if page == "문서 작업실" and request.method == "POST":
        response = studio.review(
            rows,
            options,
            save,
            URLSafeTimedSerializer(app.secret_key, salt="intake-v1"),
        )
        if response is not None:
            return response
        rows = visible(data())
        opts = options(rows)
    elif request.method == "POST":
        if page not in schema or (page == "거래처" and not g.partner):
            abort(403)
        try:
            action = "수정" if request.form.get("id") else "등록"
            subject = ""
            if "toggle" in request.form:
                if (
                    page != "계정"
                    or request.form["toggle"] == g.me["login"]
                    or (demo and request.form["toggle"] == "demo")
                ):
                    abort(403)
                g.db.execute(
                    "update users set active=1-active where login=?",
                    (request.form["toggle"],),
                )
                subject = request.form["toggle"]
                action = "상태 변경"
                invalidate(subject)
            elif "remove" in request.form:
                if page in ("거래처", "프로젝트", "계정"):
                    abort(403)
                rid = int(request.form["remove"])
                if page in ("장비", "계약") and any(
                    x.get("이전번호") == rid or (x["id"] == rid and x.get("이전번호"))
                    for x in rows[page]
                ):
                    raise ValueError("연결된 이력은 제외할 수 없습니다.")
                if page == "견적" and any(
                    x["id"] == rid and workflow.frozen(x["사업"]) for x in rows[page]
                ):
                    raise ValueError("납품된 견적은 삭제할 수 없습니다.")
                if not any(x["id"] == rid for x in rows[page]):
                    abort(403)
                if not g.db.execute(
                    "update records set deleted=1 where id=? and version=?",
                    (rid, request.form["version"]),
                ).rowcount:
                    raise ValueError("다시 조회하세요.")
                action = "제외"
                subject = rid
                ops.history(g.db, g.me["login"], rid, action)
                g.db.execute("delete from entries where record=?", (rid,))
            else:
                subject = save(page, rows) or request.form.get("아이디", "")
            ops.log(g.db, g.me["login"], page + " " + action, subject)
            g.db.commit()
            flash("변경 내용을 저장했습니다.")
            if page == "프로젝트" and action == "등록":
                return redirect("/?pid=" + str(subject))
            return redirect(request.full_path)
        except (ValueError, sqlite3.IntegrityError) as e:
            g.db.rollback()
            flash(
                "입력이 올바르지 않거나 중복된 항목입니다. "
                + (str(e) if isinstance(e, ValueError) else ""),
                "error",
            )
    today = date.today()
    due = []
    for x in rows["계약"]:
        days = (date.fromisoformat(x["종료일"]) - today).days
        if x["상태"] == "유효" and days <= 90:
            due.append((days, x))
    due.sort(key=lambda pair: pair[0])
    totals = []
    grouped = {}
    for x in rows["견적"]:
        grouped.setdefault(x["사업"], []).append(x)
    for p in rows["프로젝트"]:
        items = grouped.get(p["id"], [])
        sale, cost = [
            sum(x[key] * x["수량"] for x in items) for key in ("판매가", "매입가")
        ]
        extras = sum(x.get("추가비용", 0) * x["수량"] for x in items)
        totals.append((p, sale, cost, sale - cost - extras, extras))
    q = request.args.get("q", "").strip().casefold()
    listing = rows.get(page, [])
    phase_filter = request.args.get("phase") if page == "프로젝트" else None
    if phase_filter in schema["프로젝트"]["단계"]:
        listing = [r for r in listing if r["단계"] == phase_filter]
    else:
        phase_filter = None
    if pid:
        listing = [x for x in listing if x.get("사업") == pid]
    if q:
        listing = [
            x
            for x in listing
            if q
            in (
                " ".join(str(x[k]) for k in schema[page] if k in x)
                + " "
                + opts["project"].get(x.get("사업"), "")
            ).casefold()
        ]
    if page == "거래 원장" and request.args.get("month"):
        listing = [x for x in listing if x["거래일"][:7] == request.args["month"]]
    if page == "장비":
        listing.sort(key=lambda x: bool(x.get("교체완료")))
    if page == "매입 단가":
        listing.sort(key=lambda x: (x["모델·규격"].casefold(), x["매입가"]))
    size = request.args.get("size", 50, type=int)
    if size not in (20, 50, 100):
        size = 50
    matched = len(listing)
    pages = max(1, (len(listing) + size - 1) // size)
    number = min(pages, max(1, request.args.get("n", 1, type=int)))
    listing = listing[(number - 1) * size : number * size]
    matches = []
    status = ""
    if page == "NAS 검색":
        files, status = archive.state
        for path, body in files:
            if all(w in (path + " " + body).casefold() for w in q.split()):
                i = max(0, body.casefold().find(q.split()[-1])) if q else 0
                matches.append((path, body[max(0, i - 40) : i + 150]))
                if len(matches) >= 100:
                    break
    return render_template(
        "portal.html",
        drafted=(
            {
                r[0]
                for r in g.db.execute(
                    "select distinct subject from audit where event='서류 초안 출력'"
                )
            }
            if page == "문서 작업실"
            else set()
        ),
        checklist=studio.checklist(project, rows) if page == "문서 작업실" else {},
        shared=bool(public_host),
        backup_failed=ops.last_failure,
        **panel_data(rows, page, pid, listing),
        **workflow.context(rows, opts, page, pid),
        page=page,
        rows=rows,
        listing=listing,
        matched=matched,
        phase_filter=phase_filter,
        number=number,
        pages=pages,
        size=size,
        opts=opts,
        fields=schema.get(page, {}),
        today=today,
        due=due,
        totals=totals,
        project=project,
        pid=pid,
        demo=demo,
        q=q,
        matches=matches,
        status=status,
    )


@app.route("/quote/<int:pid>", methods=["GET", "POST"])
def quote(pid):
    if not g.sales:
        abort(403)
    rows = visible(data())
    project = next((x for x in rows["프로젝트"] if x["id"] == pid), None)
    items = [x for x in rows["견적"] if x["사업"] == pid]
    if not project or not items:
        abort(404)
    output = quotation(project, items)
    if request.method == "GET":
        ops.log(g.db, g.me["login"], "견적 다운로드", pid)
        g.db.commit()
        return send_file(output, as_attachment=True, download_name=f"ITNB-{pid}.xlsx")
    try:
        issues = compare(request.files["file"].read(), output)
        ops.log(g.db, g.me["login"], f"견적 대조 {len(issues)}건 차이", pid)
        g.db.commit()
        if issues:
            flash(f"불일치 {len(issues)}건 · " + " / ".join(issues[:6]), "error")
        else:
            flash("모든 견적 항목과 합계가 일치합니다.")
    except Exception:
        flash("이 프로젝트에서 내려받은 Excel 견적서 형식인지 확인하세요.", "error")
    return redirect("/?page=견적&pid=" + str(pid))


def invalidate(login):
    g.db.execute("insert or ignore into auth(login) values(?)", (login,))
    g.db.execute("update auth set epoch=epoch+1 where login=?", (login,))


@app.route("/password", methods=["GET", "POST"])
def password():
    if request.method == "POST":
        f = request.form
        name = g.me["login"]
        pw = f.get("new", "")
        if demo and name == "demo":
            flash("기본 체험 계정은 비밀번호를 변경할 수 없습니다.", "error")
        elif not check_password_hash(g.me["pw"], f.get("current", "")):
            flash("현재 비밀번호를 확인하세요.", "error")
        elif not 12 <= len(pw) <= 128 or pw != f.get("again") or pw == f["current"]:
            flash("다른 비밀번호를 12~128자로 두 번 입력하세요.", "error")
        else:
            invalidate(name)
            g.db.execute(
                "update users set pw=? where login=?",
                (generate_password_hash(pw), name),
            )
            g.db.execute("update auth set reset=0 where login=?", (name,))
            ops.log(g.db, name, "비밀번호 변경")
            g.db.commit()
            session.clear()
            flash("변경된 비밀번호로 로그인하세요.")
            return redirect("/login")
    return render_template("portal.html", page="비밀번호", demo=demo)


@app.post("/permissions")
def permissions():
    if not g.admin:
        abort(403)
    f = request.form
    name = f["login"]
    if name == g.me["login"] or (demo and name == "demo"):
        abort(403)
    user = g.db.execute("select * from users where login=?", (name,)).fetchone()
    if not user:
        abort(404)
    invalidate(name)
    if f.get("mode") == "reset":
        pw = f["temp"]
        if not 12 <= len(pw) <= 128:
            abort(400)
        g.db.execute(
            "update users set pw=? where login=?", (generate_password_hash(pw), name)
        )
        g.db.execute("update auth set reset=1 where login=?", (name,))
        g.db.execute("delete from attempts where login=?", (name,))
        action = "임시 비밀번호 발급"
    else:
        if f["role"] not in roles or f["pos"] not in positions:
            abort(400)
        rights = {key: key in f for key in ("partner", "sales", "ledger")}
        g.db.execute(
            "update users set role=?,pos=? where login=?", (f["role"], f["pos"], name)
        )
        g.db.execute(
            "update auth set access=? where login=?", (json.dumps(rights), name)
        )
        action = (
            "권한 변경 " + f["role"] + " " + ",".join(k for k in rights if rights[k])
        )
    ops.log(g.db, g.me["login"], action, name)
    g.db.commit()
    flash("저장했습니다. 해당 사용자는 다시 로그인해야 합니다.")
    return redirect("/?page=계정")


RESTORABLE = ("장비", "계약", "매입 단가", "영업 기회", "견적")


@app.post("/recover/<int:rid>")
def recover(rid):
    if not g.admin:
        abort(403)
    r = g.db.execute(
        "select * from records where id=? and deleted=1", (rid,)
    ).fetchone()
    if not r or r["kind"] not in RESTORABLE:
        abort(404)
    try:
        payload = json.loads(r["payload"])
        if "이전번호" in payload or payload.get("교체완료"):
            raise ValueError("연결 이력은 관리자 검토가 필요합니다.")
        # Revalidate against current options, unique fields and shipment locks.
        g.db.execute("update records set deleted=0 where id=?", (rid,))
        fields = {key: str(value) for key, value in payload.items()}
        fields.update(id=str(rid), version=request.form["version"])
        save(r["kind"], data(), fields)
        ops.history(g.db, g.me["login"], rid, "복구")
        ops.log(g.db, g.me["login"], r["kind"] + " 복구", rid)
        g.db.commit()
        flash("제외한 기록을 복구했습니다.")
    except ValueError as exc:
        g.db.rollback()
        flash(str(exc), "error")
    return redirect("/?page=운영 관리")


@app.post("/backup")
def backup():
    if not g.admin:
        abort(403)
    g.db.rollback()
    try:
        result = ops.backup(dbfile)
        ops.log(g.db, g.me["login"], "수동 백업", result.name)
        g.db.commit()
        flash("백업 완료 · " + result.name)
    except (OSError, sqlite3.Error, ValueError, subprocess.SubprocessError):
        flash("저장 공간과 백업 경로를 확인하세요.", "error")
    return redirect("/?page=운영 관리")


def panel_data(rows, page, pid, listing):
    month = request.args.get("month", "")
    total, actual, monthly = ops.finance(rows, month, pid)
    extra = dict(
        total=total,
        actual=actual,
        monthly=monthly,
        month=month,
        roles=roles,
        positions=positions,
    )
    if page == "계정":
        extra["rights"] = {
            x["login"]: json.loads(x["access"])
            for x in g.db.execute("select * from auth")
        }
    if page == "운영 관리":
        folder = home / (dbfile.stem + "-backups")
        extra.update(
            removed=[
                dict(
                    r,
                    label=" · ".join(str(v) for v in json.loads(r["payload"]).values()),
                )
                for r in g.db.execute(
                    "select * from records where deleted=1 and kind in (?,?,?,?,?) order by id desc limit 50",
                    RESTORABLE,
                )
            ],
            events=g.db.execute(
                "select * from audit order by id desc limit 200"
            ).fetchall(),
            engine="PostgreSQL" if storage.dsn else "SQLite",
            backup_error=ops.last_failure,
            backups=sorted(
                [p.name for p in folder.glob("*.dump" if storage.dsn else "*.db")],
                reverse=True,
            ),
            folder=folder,
        )
    if page in schema and page != "계정":
        allowed = {r["id"] for r in listing}
        history = {}
        for r in g.db.execute(
            "select * from revisions where rid in ("
            + (",".join("?" for _ in allowed) or "null")
            + ") order by id desc",
            tuple(allowed),
        ):
            if r["rid"] in allowed:
                history.setdefault(r["rid"], []).append(
                    (r["stamp"], r["actor"], r["action"], json.loads(r["payload"]))
                )
        extra["history"] = history
    return extra


@app.post("/post/<int:pid>")
def post_items(pid):
    if not (g.sales and g.ledger):
        abort(403)
    rows = visible(data())
    side = request.form["side"]
    items = [x for x in rows["견적"] if x["사업"] == pid]
    if not items or side not in ("매입", "매출"):
        abort(403)
    ref = request.form["ref"].strip()
    try:
        day = date.fromisoformat(request.form["day"])
        if any(
            x["사업"] == pid and x["유형"] == side and x["증빙번호"] == ref
            for x in rows["거래 원장"]
        ):
            raise ValueError("이미 사용한 증빙번호입니다. 기존 거래를 확인하세요.")
        if any(x["사업"] == pid and x["유형"] == side for x in rows["거래 원장"]):
            raise ValueError(
                "이 사업에 이미 같은 유형의 전표가 있습니다. 남은 거래만 원장에 직접 입력하세요."
            )
        if not ref or len(ref) > 80 or day > date.today():
            raise ValueError("증빙번호와 거래일을 확인하세요.")
        if request.form.get("versions") != ",".join(
            f'{x["id"]}.{x["version"]}' for x in items
        ):
            raise ValueError("견적이 변경됐습니다. 최신 값을 확인하세요.")
        if side == "매출":
            workflow.limit_sales(
                rows, pid, sum(x["판매가"] * x["수량"] for x in items), 0, items
            )
        for x in items:
            rid = insert(
                g.db,
                "거래 원장",
                dict(
                    사업=pid,
                    유형=side,
                    내역=x["모델·규격"],
                    수량=x["수량"],
                    단가=x["매입가" if side == "매입" else "판매가"],
                    거래일=str(day),
                    증빙번호=ref,
                ),
            )
            g.db.execute("insert into entries values(?,?,?)", (x["id"], side, rid))
            ops.history(g.db, g.me["login"], rid, "견적 반영")
        ops.log(g.db, g.me["login"], side + " 반영", pid)
        g.db.commit()
        flash(f"{side} {len(items)}건을 거래 원장에 저장했습니다.")
        return redirect(f"/?page=거래 원장&pid={pid}")
    except (sqlite3.IntegrityError, ValueError) as e:
        g.db.rollback()
        flash(
            (
                "이미 반영된 품목이 있습니다. 중복 저장하지 않았습니다."
                if isinstance(e, sqlite3.IntegrityError)
                else str(e)
            ),
            "error",
        )
        return redirect(f"/?page=견적&pid={pid}")


@app.post("/forms/<int:pid>")
def forms_route(pid):
    import forms

    if not g.sales:
        abort(403)
    rows = visible(data())
    items = [x for x in rows["견적"] if x["사업"] == pid]
    if not items:
        abort(404)
    mode = request.form["mode"]
    if mode not in ("order", "custom", "매입가", "판매가"):
        abort(400)
    try:
        if mode in ("order", "custom"):
            if mode == "order":
                supplier = request.form["supplier"]
                if supplier not in options(rows)["공급사"]:
                    raise ValueError("공급사를 먼저 선택하세요.")
                result = forms.order(home / "ITNB_order.xlsx", items, supplier)
            else:
                project = next(x for x in rows["프로젝트"] if x["id"] == pid)
                result = forms.custom(home / "ITNB_quote.xlsx", project, items)
            ops.log(g.db, g.me["login"], mode + " 양식 출력", pid)
            g.db.commit()
            return send_file(
                result, as_attachment=True, download_name=f"{mode}-{pid}.xlsx"
            )
        issues = forms.external(request.files["external"], items, mode)
        if issues:
            flash(
                f"불일치·확인 필요 {len(issues)}건 · " + " / ".join(issues[:6]), "error"
            )
        else:
            flash(
                "품목, 수량, 단가가 일치합니다. 문서 전체 합계와 계약 조건은 별도 확인하세요."
            )
        ops.log(g.db, g.me["login"], f"외부 문서 대조 {len(issues)}건 차이", pid)
        g.db.commit()
    except FileNotFoundError:
        flash("사용자 홈의 .itnb-hub 폴더에 해당 양식 파일을 넣어 주세요.", "error")
    except Exception as e:
        flash(
            (
                str(e)
                if isinstance(e, ValueError) and mode in ("order", "custom") and str(e)
                else "지원 양식과 표 제목, 파일 상태를 확인하세요."
            ),
            "error",
        )
    return redirect(f"/?page=견적&pid={pid}")


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
def problem(error):
    msg = {
        400: "요청한 항목을 확인해 주세요.",
        403: "권한이 없거나 요청 주소가 다릅니다.",
        404: "대상을 찾을 수 없습니다.",
        413: "파일 크기를 12 MiB 이하로 줄여 주세요.",
    }[error.code]
    return (
        f'<meta charset="utf-8"><link rel="stylesheet" href="/portal.css"><main class="login"><section><h2>{msg}</h2><a href="/">홈으로 이동</a></section></main>',
        error.code,
    )


app.config["DEMO"] = demo
studio.install(app, lambda: visible(data()), home)
workflow.install(app, lambda: visible(data()), options, schema, save, insert)

if __name__ == "__main__":
    from waitress import serve
    from threading import Timer

    init()
    ops.schedule(dbfile)
    port = 8766 if demo else 8765
    url = f"http://127.0.0.1:{port}/"
    print(url)
    if not public_host:
        Timer(1, webbrowser.open, args=[url]).start()
    serve(
        app,
        host="127.0.0.1",
        port=port,
        url_scheme="https" if public_host else "http",
        max_request_body_size=LIMIT + 65536,
    )
