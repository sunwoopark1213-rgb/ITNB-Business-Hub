"""Run locally, or set HUB_TEST_DSN to a disposable empty PostgreSQL database."""

import tempfile, os, datetime, concurrent.futures as cf, threading
from pathlib import Path
from contextlib import closing
from io import BytesIO
from openpyxl import load_workbook

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    HUB_HOME=tmp.name,
    HUB_DEMO="0",
    HUB_HTTPS_HOST="",
    HUB_NAS="",
    HUB_DATABASE_URL=os.getenv("HUB_TEST_DSN", ""),
    HUB_BACKUP_DIR=tmp.name,
)
import app

if app.storage.dsn:
    with closing(app.connect()) as guard:
        assert guard.execute("select to_regclass('users')").fetchone()[0] is None
app.init()
app.app.config.update(SERVER_NAME="127.0.0.1", TESTING=True)
day = str(datetime.date.today())


def post(c, url, **kw):
    r = c.post(url, data=kw, headers={"Origin": "http://127.0.0.1"})
    assert r.status_code in (302, 200, 503), (url, r.status_code)
    return r


c = app.app.test_client()
post(c, "/login", login="owner", password="sample-password")
post(c, "/?page=거래처", 회사명="테스트", 구분="고객사", 담당자="고객", 연락처="123")
post(
    c,
    "/?page=프로젝트",
    사업명="실습",
    고객사="테스트",
    담당계정="owner",
    단계="견적",
    예정일=day,
)
line = {"사업": 2, "모델·규격": "R760", "수량": 2, "매입가": 800000, "판매가": 1000000}
post(c, "/?page=견적", **line)
url = "/settle/2"


def settle(**kw):
    return post(c, url, day=day, **kw)


settle(action="납품", versions="3.1", qty3=1)
settle(action="납품", versions="3.1", qty3=1)
post(c, "/?page=견적", id=3, version=1, **dict(line, 판매가=1500000))
post(c, "/?page=견적", remove=3, version=1)
post(c, "/post/2", day=day, side="매출", versions="3.1", ref="A")
db = app.connect()


def one(sql):
    return db.execute(sql).fetchone()[0]


assert one("select count(*) from dispatch") == 1
assert one("select count(*) from records where kind='거래 원장'") == 0
assert one("select version from records where deleted=0 and id=3") == 1
db.commit()
settle(action="납품", versions="3.1", qty3=1, latest=1)
for revision, amount in [(0, 400000), (0, 400000), (1, 800000), (1, 700000)]:
    settle(action="청구", doc=1, due=day, bill_amount=amount, revision=revision)
assert (
    one("select count(*) from invoices") == 2
    and one("select sum(amount) from invoices") == 1100000
)
db.commit()
settle(action="청구", doc=2, due=day)
post(c, "/post/2", day=day, side="매출", versions="3.1", ref="B")
assert one("select count(*) from records where kind='거래 원장'") == 1
assert one("select payload from records where kind='거래 원장'").find("1000000") >= 0
db.commit()
assert "700,000원" in c.get("/?pid=2&doc=1").text
book = load_workbook(BytesIO(c.get("/paper/2/청구서?doc=1&bill=2").data))
assert book.active["B4"].value == 700000
bar = threading.Barrier(20)


def pay(i):
    cc = app.app.test_client()
    with cc.session_transaction() as s:
        s.update(user="owner", epoch=0)
    bar.wait()
    return post(
        cc, url, action="입금", doc=1, day=day, amount=100000, reference=str(i % 15)
    ).status_code


with cf.ThreadPoolExecutor(20) as pool:
    codes = list(pool.map(pay, range(20)))
    assert codes == [302] * 20, codes
assert one("select sum(amount) from receipts") == 1100000
assert one("select count(distinct reference) from receipts") == 11
db.commit()
print("Split delivery, invoices, frozen quote, ledger, 20 simultaneous payments PASS")
db.execute("begin immediate")
assert settle(action="취소", doc=2).status_code == 503
db.rollback()
assert one("select sum(void) from dispatch") == 0
db.commit()
post(
    c,
    "/?page=장비",
    사업=2,
    시리얼="A",
    설치위치="본사",
    설치일=day,
    **{"모델·규격": "R760"},
)
rid = one("select id from records where kind='장비'")
db.commit()
post(c, "/?page=장비", remove=rid, version=1)
assert "R760" in c.get("/?page=운영 관리").text
post(c, f"/recover/{rid}", version=1)
assert one(f"select version from records where deleted=0 and id={rid}") == 2
assert c.get("/healthz").status_code == 200
app.ops.last_failure = "테스트"
assert c.get("/healthz").status_code == 503
app.ops.last_failure = ""
db.close()
snap = app.ops.backup(app.dbfile)
assert (Path(tmp.name) / snap.name).is_file()
if os.getenv("HUB_TEST_EXPORT"):
    target = Path(os.environ["HUB_TEST_EXPORT"])
    with target.open("xb") as f:
        f.write(snap.read_bytes())
print("Lock timeout 503 + backup PASS")
