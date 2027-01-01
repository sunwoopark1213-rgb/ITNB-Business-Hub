from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from threading import Thread
import os
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as pw, tempfile.TemporaryDirectory() as root:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
    page = browser.new_page()
    page.set_default_timeout(3000)
    server = ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)
    Thread(target=server.serve_forever, daemon=True).start()
    page.goto(f"http://127.0.0.1:{server.server_port}/")
    count = page.locator("details").count
    assert count() == 5
    page.get_by_text("R760", exact=True).click()
    assert count() == 2
    page.select_option("#kind", "검수")
    assert count() == 1
    folder = Path(root) / "고객" / "사업"
    folder.mkdir(parents=True)
    (folder / "발주서.csv").write_bytes("장비,납품".encode("cp949"))
    (folder / "내역.xlsx").touch()
    (folder / ".env").touch()
    page.set_input_files("#folder", root)
    page.wait_for_selector("details")
    assert count() == 2
    page.select_option("#project", "고객 / 사업")
    page.fill("#query", "고객 납품")
    assert count() == 1
    page.click("summary")
    assert "장비,납품" in page.inner_text("details")
    page.fill("#query", "없는문서")
    assert count() == 0
    page.click("#reset")
    assert count() == 5
    browser.close()
    print("PASS")
