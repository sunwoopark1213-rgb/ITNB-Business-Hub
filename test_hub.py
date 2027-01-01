from werkzeug.serving import make_server
from openpyxl import Workbook
from docx import Document
from reportlab.pdfgen.canvas import Canvas
from threading import Thread
import os
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as pw, tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as tempdb:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
    page = browser.new_page()
    page.set_default_timeout(3000)
    os.environ.update(HUB_DEMO="1", HUB_HOME=tempdb)
    import app

    app.init()
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    page.goto(f"http://127.0.0.1:{server.server_port}/")
    page.click("button")
    page.wait_for_selector("nav")
    page.goto(f"http://127.0.0.1:{server.server_port}/search")
    count = page.locator("details").count
    assert count() == 5
    page.get_by_text("R760", exact=True).click()
    assert count() == 2
    page.select_option("#kind", "검수")
    assert count() == 1
    folder = Path(root) / "고객" / "사업"
    folder.mkdir(parents=True)
    (folder / "발주서.csv").write_bytes("장비,납품".encode("cp949"))
    (folder / "손상.xlsx").write_bytes(b"broken")
    wb = Workbook()
    wb.active.merge_cells("A1:B1")
    wb.active["A1"] = "한글모델760"
    wb.save(folder / "내역.xlsx")
    doc = Document()
    doc.add_table(1, 1).cell(0, 0).text = "서버검수123"
    doc.save(folder / "결과.docx")
    pdf = Canvas(str(folder / "자료.pdf"))
    pdf.drawString(100, 700, "PDF987")
    pdf.save()
    (folder / ".env").touch()
    page.set_input_files("#folder", root)
    page.get_by_text("내 폴더", exact=False).first.wait_for()
    assert count() == 5
    assert "읽기 실패 1건" in page.inner_text("#status")
    for term in ("한글모델760", "서버검수123", "pdf987"):
        page.fill("#query", term)
        assert count() == 1
    page.fill("#query", "")
    assert (
        page.request.post(
            f"http://127.0.0.1:{server.server_port}/read/pdf", data="test"
        ).status
        == 403
    )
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
