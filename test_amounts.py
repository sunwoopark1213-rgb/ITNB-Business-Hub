"""Independent won calculations and end-to-end checks using only temporary data."""

import os, tempfile, datetime, json
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from openpyxl import load_workbook
from werkzeug.datastructures import FileStorage
from contextlib import closing

tmp = tempfile.TemporaryDirectory()
os.environ.update(HUB_DEMO="1", HUB_HOME=tmp.name, HUB_HTTPS_HOST="", HUB_NAS="")
import app, forms

app.init()
app.app.config.update(SERVER_NAME="127.0.0.1", TESTING=True)
c = app.app.test_client()
day = str(datetime.date.today())


def post(url, **fields):
    r = c.post(url, data=fields, headers={"Origin": "http://127.0.0.1"})
    assert r.status_code in (200, 302), (url, r.status_code)
    return r


def book(url):
    r = c.get(url)
    assert r.status_code == 200
    return load_workbook(BytesIO(r.data)).active


def scalar(sql, *args):
    with closing(app.connect()) as db:
        return db.execute(sql, args).fetchone()[0]


def gross(net):
    return int(
        (Decimal(net) * Decimal("1.10")).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    )


post("/login", login="demo", password="demo")
for unit in [1, 4, 5, 6, 9, 10, 14, 15, 16, 101, 999995, 10**10]:
    pid = int(post("/practice").location.split("=")[-1])
    url = "/settle/" + str(pid)
    q = pid + 1
    fields = {
        "id": q,
        "version": 1,
        "사업": pid,
        "모델·규격": "TEST",
        "수량": 2,
        "매입가": 2,
        "추가비용": 1,
        "판매가": unit,
    }
    assert post("/?page=견적", **fields).status_code == 302
    assert f"{2*unit-6:,}원" in c.get(f"/?page=견적&pid={pid}").text
    for invalid in ["0", "-1", "1.2", "1e5", "10000000001"]:
        assert (
            post("/?page=견적", **dict(fields, 판매가=invalid, version=2)).status_code
            == 200
        )
    assert book(f"/quote/{pid}")["D6"].value == gross(unit * 2)
    docs = []
    total = 0
    for n in [1, 2]:
        payload = {"qty" + str(q): 1}
        if docs:
            payload["latest"] = docs[-1]
        post(url, action="납품", versions=f"{q}.2", day=day, **payload)
        doc = scalar("select max(id) from dispatch where pid=?", pid)
        docs.append(doc)
        paper = book(f"/paper/{pid}/납품서?doc={doc}")
        amount = gross(n * unit) - gross((n - 1) * unit)
        assert (
            paper["B4"].value == unit
            and paper["B5"].value == amount - unit
            and paper["B6"].value == amount
        )
        total += amount
        post(url, action="청구", doc=doc, bill_amount=amount, due=day, day=day)
        assert book(f"/paper/{pid}/청구서?doc={doc}")["B4"].value == amount
        for bad in [0, -1, amount + 1]:
            post(url, action="입금", doc=doc, amount=bad, day=day, reference="bad")
        assert scalar("select count(*) from receipts where dispatch=?", doc) == 0
        post(url, action="입금", doc=doc, amount=amount, day=day, reference="A")
        assert "남은 금액 0원" in c.get(f"/?pid={pid}&doc={doc}").text
    assert total == gross(2 * unit)
    rec = scalar("select id from receipts where dispatch=?", docs[0])
    post(url, action="입금 취소", doc=docs[0], receipt=rec)
    html = c.get(f"/?pid={pid}&doc={docs[0]}").text
    assert f"남은 금액 {gross(unit):,}원" in html and 'value="연습-2"' in html
    post(url, action="취소", doc=docs[0])
    assert scalar("select count(*) from dispatch where pid=? and void=0", pid) == 2
    for side in ["매입", "매출"]:
        for ref in ["A", "B"]:
            post(f"/post/{pid}", side=side, day=day, ref=ref, versions=f"{q}.2")
    with closing(app.connect()) as db:
        ledger = [
            json.loads(r[0])
            for r in db.execute("select payload from records where kind='거래 원장'")
        ]
        totals = app.ops.finance({"거래 원장": ledger}, pid=pid)[0]
        assert (
            totals["매출"] == 2 * unit
            and totals["매입"] == 4
            and totals["이익"] == 2 * unit - 4
        )
print("12 prices, 24 split deliveries, invoices, receipts, reversals, ledger PASS")
for raw in ("1,00", "1_000", "1000.1", "-1000", "1e3", "NaN"):
    try:
        forms.number(raw)
    except ValueError:
        continue
    raise AssertionError(raw)
assert forms.number("1,000원") == 1000
line = {"모델·규격": "R", "수량": 2, "매입가": 600, "판매가": 1000}
for field in ["매입가", "판매가"]:
    content = "모델,수량,매입가,판매가\nR,2,600,1000"
    assert not forms.external(
        FileStorage(BytesIO(content.encode()), filename="test.csv"), [line], field
    )
print("External price columns and invalid currency PASS")
