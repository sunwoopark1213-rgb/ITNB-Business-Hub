"""Exercise a first session, payment checks and all-or-none import."""

import os, tempfile, threading
from pathlib import Path
from io import BytesIO
from openpyxl import Workbook, load_workbook
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(HUB_DEMO="1", HUB_HOME=tmp, HUB_NAS="", HUB_HTTPS_HOST="")
    import app

    app.init()
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
        t = browser.new_page(
            viewport=dict(width=1360, height=900), reduced_motion="reduce"
        )
        t.set_default_timeout(4000)
        errors = []
        t.on("pageerror", lambda e: errors.append(str(e)))

        def shot(key):
            if os.getenv("HUB_SHOTS"):
                t.screenshot(path=str(Path(os.environ["HUB_SHOTS"]) / (key + ".png")))

        def step(key):
            t.wait_for_selector("#settle")
            t.evaluate("window.scrollTo(0,0)")
            shot(key)

        t.goto(url)
        t.click("button")
        t.wait_for_selector("#quick button")
        shot("01")
        t.click("#quick button")
        step("02")
        assert "2,200,000원" in t.inner_text("#settle")
        t.fill("[data-price]", "1")
        assert "1,100,000원" in t.inner_text("#delivery-preview")
        t.fill("[data-price]", "2")
        t.click('button[value="납품"]')
        t.wait_for_selector('button[value="청구"]')
        step("03")
        with t.expect_download() as download:
            t.click("text=납품서 다운로드")
        with download.value.path().open("rb") as f:
            assert load_workbook(f).active["B6"].value == 2200000
        t.click('button[value="청구"]')
        t.wait_for_selector("[name=amount]")
        step("04")
        t.fill("[name=amount]", "1000000")
        t.click('button[value="입금"]')
        t.wait_for_selector("text=남은 금액 1,200,000원")
        step("05")
        t.fill("[name=reference]", "연습-1")
        t.click('button[value="입금"]')
        t.wait_for_selector(".error")
        assert "1,200,000원" in t.inner_text("#settle")
        t.click('button[value="입금"]')
        t.wait_for_selector("text=남은 금액 0원")
        step("06")
        t.click("text=고객사 현황 보기")
        t.wait_for_selector("text=고객사 통합 현황", state="visible")
        shot("07")
        t.click(".startbox a.row")
        t.click("summary:has-text('복제')")
        t.fill("[name=name]", "사본")
        t.fill("[name=date]", "2029-01-01")
        t.check("[name=items]")
        t.click("text=새 사업 생성")
        t.wait_for_selector("text=입력 수량 납품 등록")
        assert "2,200,000원" in t.inner_text("#settle")
        t.click("nav a:text-is('거래 관리')")
        t.click(".subtabs a:text-is('거래처')")
        t.click("summary:has-text('Excel')")
        b = Workbook()
        b.active.append(["회사명", "구분", "담당자", "연락처"])
        b.active.append(["연습거래처", "공급사", "테스트", "내선 101"])
        b.active.append(["연습거래처", "공급사", "테스트", "내선 102"])
        path = Path(tmp) / "bulk.xlsx"

        def preview():
            b.save(path)
            t.set_input_files("#batch input", path)
            t.click("#batch button")

        preview()
        t.wait_for_selector("text=3행 ·")

        def imported():
            with app.connect() as db:
                return db.execute(
                    "select count(*) from records where kind='거래처' and payload like '%연습거래처%'"
                ).fetchone()[0]

        assert imported() == 0
        b.active["A3"] = "연습거래처2"
        preview()
        t.wait_for_selector("#commit button")
        assert imported() == 0
        t.click("#commit button")
        t.wait_for_selector("text=2건을 저장했습니다.")
        t.wait_for_selector("text=연습거래처2")
        assert imported() == 2
        labels = t.locator("nav a").all_text_contents()
        assert labels == [
            "홈",
            "문서 작업실",
            "거래 관리",
            "대금 관리",
            "단가 비교",
            "자료 검색",
            "설정",
        ]
        for anchor in t.locator("nav a").evaluate_all("links=>links.map(x=>x.href)"):
            assert t.goto(anchor).status == 200
        t.goto(url + "/?page=견적")
        t.click("#add")
        t.fill('[name="수량"]', "2")
        t.fill('[name="매입가"]', "800000")
        t.fill("#extra", "20000")
        t.fill("#margin", "20")
        t.fill("#discount", "10")
        assert t.input_value('[name="판매가"]') == "922500"
        assert "205,000" in t.inner_text("#estimate")
        assert not errors, errors
        browser.close()
    server.shutdown()
    print("Workflow PASS")
