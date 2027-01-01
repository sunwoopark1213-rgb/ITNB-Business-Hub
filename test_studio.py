"""Isolated Excel → project → documents and browser regression checks."""

import os, tempfile, threading, re
from contextlib import closing
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
from docx import Document
from openpyxl import load_workbook, Workbook
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(HUB_DEMO="1", HUB_HOME=tmp, HUB_HTTPS_HOST="", HUB_NAS="")
    import app, studio, forms

    app.init()
    app.app.config.update(SERVER_NAME=None, TESTING=True)
    base = "http://127.0.0.1:8766"
    c = app.app.test_client()
    url = "/?page=문서 작업실"

    def post(path, **kw):
        return c.post(path, base_url=base, headers={"Origin": base}, data=kw)

    def count():
        with closing(app.connect()) as db:
            return db.execute("select count(*) from records").fetchone()[0]

    post("/login", login="demo", password="demo")
    raw = c.get("/studio/sample", base_url=base).data
    d = studio.read_quote(raw)
    assert d["gross"] == 2200000
    order = Workbook()
    sh = order.active
    sh.title = "발주서"
    sh["G20"] = "수량"
    for address, value in {
        "C21": "R760",
        "G21": 2,
        "H21": 800000,
        "K21": 1600000,
        "D18": 1600000,
        "F18": 160000,
        "K18": 1760000,
    }.items():
        sh[address] = value
    studio.match_order(forms.output(order).getvalue(), d)
    assert d["matched"]
    for key in ["C21", "G21", "H21", "K21", "D18", "F18", "K18"]:
        old = sh[key].value
        sh[key] = 1
        try:
            studio.match_order(forms.output(order).getvalue(), studio.read_quote(raw))
        except ValueError:
            pass
        else:
            raise AssertionError(key)
        sh[key] = old
    n = count()
    for coord, value in [
        ("D3", 2),
        ("D4", 300),
        ("D5", 300),
        ("D6", 300),
        ("C3", "=1+1"),
        ("B3", 0),
    ]:
        b = load_workbook(BytesIO(raw))
        b.active[coord] = value
        result = post(url, quote=(forms.output(b), "bad.xlsx"))
        assert 'id="approve"' not in result.text and 'class="error"' in result.text
    assert count() == n
    r = post(url, quote=(BytesIO(raw), "good.xlsx"))
    token = re.search('name="confirm" value="([^"]+)"', r.text)[1]
    for fields in [
        dict(confirm=token + "x"),
        dict(confirm=token, cost0="1200000"),
        dict(confirm=token, cost0="0"),
    ]:
        post(url, accept="on", due="2028-01-01", **fields)
    assert count() == n
    with closing(app.connect()) as db:
        db.execute("insert into users values('worker','테스트','프로','직원','',1)")
        db.commit()
    with c.session_transaction(base_url=base) as session:
        session.update(user="worker", epoch=0)
    assert c.get(url, base_url=base).status_code == 403
    assert post("/studio/6/bundle").status_code == 403
    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME"))
        t = browser.new_page(reduced_motion="reduce")
        t.set_default_timeout(4500)
        errors = []
        t.on("pageerror", lambda e: errors.append(str(e)))
        t.goto(f"http://127.0.0.1:{server.server_port}")
        t.click("button")
        t.click("#stop")
        t.click('nav a:text-is("문서 작업실")')

        def shot(name):
            if os.getenv("STUDIO_SHOTS"):
                t.screenshot(
                    path=os.path.join(os.environ["STUDIO_SHOTS"], name + ".jpg"),
                    quality=84,
                )

        shot("ITNB-Studio")
        t.set_input_files(
            "[name=quote]",
            dict(name="sample.xlsx", mimeType="application/octet-stream", buffer=raw),
        )
        t.click("#intake button")
        t.wait_for_selector("#approve")
        assert "400,000원" in t.inner_text("#gross-margin") and count() == n
        shot("ITNB-Review")
        t.fill("[name=cost0]", "1200000")
        assert t.is_visible("#loss")
        t.fill("[name=cost0]", "800000")
        t.check("[name=accept]")
        t.click("#approve button")
        t.wait_for_selector("text=서류 초안 ZIP 다운로드")
        shot("ITNB-Bundle")
        assert count() == n + 3
        with t.expect_download() as event:
            t.click("text=서류 초안 ZIP 다운로드")
        with ZipFile(event.value.path()) as z:
            assert not z.testzip() and len(z.namelist()) == 6
            assert (
                load_workbook(BytesIO(z.read("고객용/견적서.xlsx"))).active["D6"].value
                == 2200000
            )
            assert (
                load_workbook(BytesIO(z.read("내부용_원가포함/발주서_초안.xlsx")))
                .active["B4"]
                .value
                == 1600000
            )
            assert (
                "2,200,000"
                in Document(BytesIO(z.read("검토용/대금청구서_초안.docx")))
                .tables[0]
                .cell(3, 1)
                .text
            )
        t.check("[name=done][value=견적서]")
        t.click("text=확인 상태 저장")
        t.wait_for_selector("text=서류 확인 상태를 저장했습니다.")
        assert t.is_checked("[name=done][value=견적서]")
        post("/login", login="demo", password="demo")
        post(url, confirm=token, accept="on", due="2028-01-01", cost0="800000")
        assert count() == n + 3
        t.set_viewport_size(dict(width=390, height=830))
        assert t.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors, errors
        browser.close()
    server.shutdown()
    print("Studio PASS")
