import os, tempfile, threading
from io import BytesIO
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from openpyxl import load_workbook

with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(HUB_DEMO="1", HUB_HOME=tmp)
    import app

    app.init()
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
        t = browser.new_page()
        t.set_default_timeout(3500)
        errors = []
        t.on("pageerror", lambda e: errors.append(str(e)))
        t.goto(url)
        t.click("button")
        t.click("#next")
        assert t.locator("nav .focus").count() == 1
        t.click("#stop")
        t.reload()
        assert not t.locator("#guide").is_visible()
        # Distinct arcs and exact stage filters, including empty stages.
        angles = t.locator(".ring circle[transform]").evaluate_all(
            "els => els.map(el => el.transform.baseVal[0].angle)"
        )
        assert [round(x) for x in angles] == [-90, 30, 150]
        for phase, count in [("견적", 1), ("수주", 1), ("납품", 1), ("보류", 0)]:
            t.click(f'.legend a:has-text("{phase}")')
            assert t.locator("tbody mark[data-state]").count() == count
            assert t.locator(f'tbody mark[data-state="{phase}"]').count() == count
            t.goto(url)
        t.set_viewport_size(dict(width=390, height=844))
        t.click("#all-menu")
        assert t.get_attribute("#all-menu", "aria-expanded") == "true"
        t.click('nav a:text-is("대금 관리")')
        assert t.locator("td[data-label=단가]").first.is_visible()
        assert t.evaluate("document.documentElement.scrollWidth<=innerWidth")
        t.click("#all-menu")
        t.keyboard.press("Escape")
        assert t.get_attribute("#all-menu", "aria-expanded") == "false"
        t.set_viewport_size(dict(width=1280, height=820))
        t.click("nav a:text-is('거래 관리')")
        t.click("table a")
        t.click("#project a:has-text('견적')")
        t.locator(".edit").first.click()
        t.click("#cancel")
        t.click("#add")
        assert t.input_value('[name="id"]') == ""
        t.select_option("#price", index=1)
        assert t.input_value('[name="매입가"]') == "4850000"
        for name, v in [("모델·규격", "서버"), ("수량", "2"), ("매입가", "800")]:
            t.fill(f'[name="{name}"]', v)
        t.fill("#margin", "20")
        t.fill("#extra", "80")
        t.fill("#discount", "10")
        assert t.input_value('[name="판매가"]') == "990"
        t.fill("#extra", "0")
        t.fill("#discount", "0")
        assert t.input_value('[name="판매가"]') == "1000"
        t.click("#editor button:text-is('저장')")
        t.wait_for_selector(".message")
        with t.expect_download() as event:
            t.click(".primary")
        book = load_workbook(event.value.path().open("rb"))
        assert book.active["C3"].value == 1000
        assert "매입가" not in str(list(book.active.values))
        book.active["D3"] = 1
        path = Path(tmp) / "check.xlsx"
        book.save(path)
        t.set_input_files("input[type=file]", path)
        t.click("button:text-is('견적 검증')")
        assert "D3" in t.inner_text(".error")
        t.on("dialog", lambda box: box.accept())
        t.fill(".post [name=ref]", "UAT-001")
        t.click(".post button")
        t.wait_for_selector("text=이 사업에 이미 같은 유형의 전표가 있습니다")
        t.goto(url + "/?page=견적&pid=6")
        t.fill(".post [name=ref]", "UAT-001")
        t.click(".post button")
        t.wait_for_selector("text=UAT-001")
        t.click("nav a:text-is('자료 검색')")
        t.click("text=R760")
        assert t.locator("details").count() == 2
        assert not errors, errors
        browser.close()
    server.shutdown()
    c = app.app.test_client()

    def post(path, d):
        return c.post(path, data=d, base_url=url, headers={"Origin": url})

    assert post("/login", {"login": "demo", "password": "demo"}).status_code == 302
    assert (
        post(
            "/?page=계정",
            dict(
                아이디="staff",
                이름="테스트",
                직급="프로",
                권한="직원",
                비밀번호="test-password",
            ),
        ).status_code
        == 302
    )
    post("/logout", {})
    assert (
        post("/login", dict(login="staff", password="test-password")).status_code == 302
    )
    for path in [
        "/?page=계정",
        "/?page=경영 현황",
        "/?page=NAS 검색",
        "/quote/6",
        "/?page=견적",
        "/?pid=6",
    ]:
        assert c.get(path, base_url=url).status_code == 403, path
    assert c.post("/logout", base_url=url).status_code == 403
    assert (
        post(
            "/?page=계약",
            dict(
                사업="6",
                계약명="test",
                개시일="2026-01-01",
                종료일="2026-01-02",
                상태="유효",
            ),
        ).status_code
        == 200
    )
    with app.connect() as db:
        assert not db.execute(
            "select * from records where kind='계약' and payload like '%test%'"
        ).fetchall()
    folder = Path(tmp) / "share"
    folder.mkdir()
    (folder / "sample.txt").write_text("mock", encoding="utf8")
    arc = app.Archive(folder)
    arc.scan()
    assert arc.state[0] == [("sample.txt", "mock")]
    print("PASS")
