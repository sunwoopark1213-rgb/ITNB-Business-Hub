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
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=LIMIT + 65536,
    TRUSTED_HOSTS=["127.0.0.1"],
)
archive = Archive(None if demo else os.getenv("HUB_NAS"))
dbfile = home / ("demo.db" if demo else "hub.db")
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
    "계정": {
        "아이디": "text",
        "이름": "text",
        "직급": positions,
        "권한": roles,
        "비밀번호": "password",
    },
}


def connect():
    db = sqlite3.connect(dbfile, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def insert(db, k, d):
    return db.execute(
        "insert into records(kind,payload) values(?,?)",
        (k, json.dumps(d, ensure_ascii=False)),
    ).lastrowid


def init():
    with connect() as db:
        db.executescript(
            """create table if not exists users(login text primary key,name text,pos text,role text,pw text,active integer default 1);
        create table if not exists records(id integer primary key,kind text,payload text,version integer default 1,deleted integer default 0);"""
        )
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
    archive.start()


@app.before_request
def before():
    if request.method == "POST" and request.headers.get(
        "Origin"
    ) != request.host_url.rstrip("/"):
        abort(403)
    g.db = connect()
    g.me = g.db.execute(
        "select * from users where active=1 and login=?", (session.get("user"),)
    ).fetchone()
    if request.path in ("/login", "/portal.css", "/portal.js"):
        return
    if not g.me:
        return redirect("/login")
    g.admin = g.me["role"] in roles[:2]
    g.sales = g.admin or g.me["role"] == "영업"
    g.menu = ["홈", "거래처", "프로젝트", "장비", "계약", "영업 기회", "자료 검색"]
    if g.sales:
        g.menu += ["매입 단가", "견적"]
    if g.admin:
        g.menu += ["경영 현황", "NAS 검색", "계정"]
    if request.method == "POST":
        g.db.execute("begin immediate")


@app.teardown_request
def close(error):
    if "db" in g:
        g.db.close()


@app.after_request
def headers(r):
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
    if request.method == "POST":
        g.db.execute("begin immediate")
    first = not g.db.execute("select 1 from users").fetchone()
    if request.method == "POST":
        name = request.form.get("login", "").strip()
        pw = request.form.get("password", "")
        if first and 1 <= len(name) <= 50 and 12 <= len(pw) <= 128:
            g.db.execute(
                "insert into users values(?,?,?,?,?,1)",
                (name, name, "관리자", "관리자", generate_password_hash(pw)),
            )
            g.db.commit()
        u = g.db.execute(
            "select pw from users where active=1 and login=?", (name,)
        ).fetchone()
        if u and check_password_hash(u[0], pw):
            session.clear()
            session.permanent = True
            session["user"] = name
            return redirect("/")
        flash(
            "아이디와 비밀번호를 확인하세요. 최초 비밀번호는 12~128자입니다.", "error"
        )
    return render_template("portal.html", first=first, demo=demo, page="로그인")


@app.post("/logout")
def logout():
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


def data():
    rows = {k: [] for k in schema}
    for r in g.db.execute("select * from records where deleted=0 order by id desc"):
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


def save(k, rows):
    f = request.form
    opts = options(rows)
    d = {}
    for label, t in schema[k].items():
        v = f.get(label, "").strip() if t != "password" else f.get(label, "")
        if not v or len(v) > 128:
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
    if rid and not old:
        abort(403)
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
        for x in data()[k]
    ):
        raise ValueError("이미 등록된 내역입니다.")
    if rid:
        if not g.db.execute(
            "update records set payload=?, version=version+1 where id=? and version=?",
            (json.dumps(d), rid, f.get("version")),
        ).rowcount:
            raise ValueError("자료가 변경됐습니다. 다시 열어 주세요.")
    else:
        insert(g.db, k, d)


@app.route("/", methods=["GET", "POST"])
def portal():
    page = request.args.get("page", "홈")
    if page not in g.menu:
        abort(403)
    rows = visible(data())
    opts = options(rows)
    pid = request.args.get("pid", type=int)
    if pid and pid not in opts["project"]:
        abort(403)
    project = next((x for x in rows["프로젝트"] if x["id"] == pid), None)
    if request.method == "POST":
        if page not in schema or (page == "거래처" and not g.sales):
            abort(403)
        try:
            if "toggle" in request.form:
                if page != "계정" or request.form["toggle"] == g.me["login"]:
                    abort(403)
                g.db.execute(
                    "update users set active=1-active where login=?",
                    (request.form["toggle"],),
                )
            elif "remove" in request.form:
                if page in ("거래처", "프로젝트", "계정"):
                    abort(403)
                rid = int(request.form["remove"])
                if not any(x["id"] == rid for x in rows[page]):
                    abort(403)
                if not g.db.execute(
                    "update records set deleted=1 where id=? and version=?",
                    (rid, request.form["version"]),
                ).rowcount:
                    raise ValueError("다시 조회하세요.")
            else:
                save(page, rows)
            g.db.commit()
            flash("변경 내용을 저장했습니다.")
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
    for p in rows["프로젝트"]:
        items = [x for x in rows["견적"] if x["사업"] == p["id"]]
        sale, cost = [
            sum(x[key] * x["수량"] for x in items) for key in ("판매가", "매입가")
        ]
        totals.append((p, sale, cost, sale - cost))
    q = request.args.get("q", "").strip().casefold()
    listing = rows.get(page, [])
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
    if page == "매입 단가":
        listing.sort(key=lambda x: (x["모델·규격"].casefold(), x["매입가"]))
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
        page=page,
        rows=rows,
        listing=listing,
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
        return send_file(output, as_attachment=True, download_name=f"ITNB-{pid}.xlsx")
    try:
        issues = compare(request.files["file"].read(), output)
        if issues:
            flash(f"불일치 {len(issues)}건 · " + " / ".join(issues[:6]), "error")
        else:
            flash("모든 견적 항목과 합계가 일치합니다.")
    except Exception:
        flash("이 프로젝트에서 내려받은 Excel 견적서 형식인지 확인하세요.", "error")
    return redirect("/?page=견적&pid=" + str(pid))


if __name__ == "__main__":
    from waitress import serve
    from threading import Timer

    init()
    port = 8766 if demo else 8765
    url = f"http://127.0.0.1:{port}/"
    print(url)
    Timer(1, webbrowser.open, args=[url]).start()
    serve(app, host="127.0.0.1", port=port, max_request_body_size=LIMIT + 65536)
