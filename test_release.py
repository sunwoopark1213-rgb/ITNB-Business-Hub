"""Integration tests with an isolated SQLite database."""

import os, tempfile, sqlite3
from io import BytesIO
from datetime import date
from pathlib import Path
from contextlib import closing
from openpyxl import Workbook, load_workbook
from docx import Document

with tempfile.TemporaryDirectory() as folder:
    os.environ.update(
        HUB_DATABASE_URL="",
        HUB_BACKUP_DIR="",
        HUB_DEMO="0",
        HUB_HOME=folder,
        HUB_NAS="",
    )
    import app, operations, forms

    app.app.testing = True
    app.init()
    base = "http://127.0.0.1:8765"
    client = app.app.test_client()
    staff = app.app.test_client()

    def post(url, d, c=client, status=302):
        r = c.post(url, data=d, base_url=base, headers={"Origin": base})
        assert r.status_code == status, (url, r.status_code, r.text[-150:])
        return r

    def get(url, c=client, status=200):
        r = c.get(url, base_url=base)
        assert r.status_code == status, (url, r.status_code)
        return r.text

    def save(k, **data):
        post("/?page=" + k, data)

    today = str(date.today())
    post("/login", dict(login="owner", password="fresh-test-pass"))
    save(
        "계정",
        아이디="new",
        이름="테스트",
        직급="프로",
        권한="직원",
        비밀번호="initial-test",
    )
    save("거래처", 회사명="가상", 구분="고객사", 담당자="가상", 연락처="123")
    save(
        "프로젝트",
        사업명="샘플",
        고객사="가상",
        담당계정="new",
        단계="수주",
        예정일=today,
    )
    line = {"사업": 2, "모델·규격": "R100", "수량": 2, "매입가": 500, "판매가": 600}
    save("견적", **line)
    post("/login", dict(login="new", password="initial-test"), staff)
    get("/?page=거래 원장", staff, 403)
    post("/permissions", dict(login="new", role="직원", pos="프로", ledger="on"))
    get("/", staff, 302)
    post("/login", dict(login="new", password="initial-test"), staff)
    get("/?page=거래 원장", staff)
    get("/?page=견적", staff, 403)
    post("/permissions", dict(login="new", mode="reset", temp="changed-test"))
    post("/login", dict(login="new", password="changed-test"), staff)
    assert get("/", staff, 302)
    post(
        "/password",
        dict(current="changed-test", new="other-secure", again="other-secure"),
        staff,
    )
    post("/login", dict(login="new", password="other-secure"), staff)
    get("/", staff)
    for side in ["매입", "매출", "매출"]:
        post("/post/2", dict(side=side, day=today, ref="proof", versions="3.1"))
    save(
        "거래 원장",
        사업=2,
        유형="비용",
        내역="운송",
        수량=1,
        단가=50,
        거래일=today,
        증빙번호="f",
    )
    assert "150원" in get("/?page=경영 현황")
    assert "150원" in get("/?page=거래 원장&month=" + today[:7])
    assert "150원" not in get("/?page=거래 원장&month=1999-01")
    save(
        "계약",
        사업=2,
        계약명="유지보수",
        개시일="2024-01-01",
        종료일="2024-12-31",
        상태="유효",
    )
    save(
        "계약",
        사업=2,
        계약명="연장",
        개시일="2025-01-01",
        종료일="2025-12-31",
        상태="유효",
        previous=7,
        version=1,
    )
    assert "갱신완료" in get("/?page=계약")
    save(
        "장비",
        사업=2,
        시리얼="S-1",
        설치위치="센터",
        설치일=today,
        **{"모델·규격": "R100"}
    )
    save(
        "장비",
        사업=2,
        시리얼="S-2",
        설치위치="센터",
        설치일=today,
        previous=9,
        version=1,
        **{"모델·규격": "R200"}
    )
    assert "교체 완료" in get("/?page=장비")
    for ext in ["csv", "docx", "xlsx"]:
        for value in [1200, 1000]:
            rows = [["품명", "수량", "단가", "금액"], ["R100", 2, 600, value]]
            raw = BytesIO()
            if ext == "csv":
                raw.write(("\n".join(",".join(map(str, row)) for row in rows)).encode())
            if ext == "xlsx":
                w = Workbook()
                for row in rows:
                    w.active.append(row)
                w.save(raw)
            if ext == "docx":
                doc = Document()
                table = doc.add_table(rows=2, cols=4)
                for i, row in enumerate(rows):
                    for j, v in enumerate(row):
                        table.cell(i, j).text = str(v)
                doc.save(raw)
            raw.seek(0)
            post("/forms/2", {"mode": "판매가", "external": (raw, "test." + ext)})
            assert ("금액 오류" if value == 1000 else "단가가 일치") in get(
                "/?page=견적&pid=2"
            ), ext
    post("/backup", {})
    assert "수동 백업" in get("/?page=운영 관리")
    snap = operations.backup(app.dbfile, True)
    with closing(app.connect()) as db:
        db.execute("delete from records")
        db.commit()
    operations.restore(app.dbfile, snap.name)
    with closing(app.connect()) as db:
        assert db.execute("select count(*) from records").fetchone()[0] == 10
        assert (
            db.execute("select count(*) from audit where event='복원'").fetchone()[0]
            == 1
        )
    print("PASS")
    from werkzeug.datastructures import FileStorage

    template = Path(folder) / "ITNB_order.xlsx"
    w = Workbook()
    w.active.title = "발주서"
    w.active.merge_cells("K21:L22")
    w.active["G20"] = "수량"
    w.active["C20"] = "상세내역"
    w.save(template)
    generated = forms.order(template, [line], "가상공급사")
    assert not forms.external(
        FileStorage(generated, filename="order.xlsx"), [line], "매입가"
    )
    w = Workbook()
    w.active.append(
        ["{{고객사}}", "{{모델1}}", "{{수량1}}", "{{단가1}}", "{{금액1}}", "{{합계}}"]
    )
    template = Path(folder) / "ITNB_quote.xlsx"
    w.save(template)
    generated = forms.custom(template, {"고객사": "가상", "사업명": "가상"}, [line])
    assert load_workbook(generated).active["F1"].value == 1320
    print("Template PASS")
