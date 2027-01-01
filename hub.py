"""Loopback-only, in-memory document text extractor for trusted local files."""
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

ROOT = Path(__file__).parent
LIMIT = 12 * 1024 * 1024
ASSETS = {"/": ("index.html", "text/html"), "/hub.css": ("hub.css", "text/css"),
          "/hub.js": ("hub.js", "text/javascript")}


def lines(stream, kind):
    if kind == "pdf":
        reader = PdfReader(stream)
        if reader.is_encrypted:
            raise ValueError("encrypted")
        for i, page in enumerate(reader.pages, 1):
            text = page.extract_text().strip()
            if text:
                yield f"[{i}쪽]"
            yield text
        return
    with ZipFile(stream) as archive:
        if sum(f.file_size for f in archive.infolist()) > 64 * 1024 * 1024:
            raise ValueError("large archive")
    stream.seek(0)
    if kind == "xlsx":
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book:
                if sheet.sheet_state == "visible":
                    for i, row in enumerate(sheet.values, 1):
                        values = " | ".join(str(v) for v in row if v is not None)
                        if values:
                            yield f"[{sheet.title} {i}행] {values}"
        finally:
            book.close()
    elif kind == "docx":
        doc = Document(stream)
        for paragraph in doc.paragraphs:
            yield paragraph.text
        for table in doc.tables:
            for row in table.rows:
                yield " | ".join(cell.text for cell in row.cells)


def extract(data, kind):
    parts, size = [], 0
    for line in lines(BytesIO(data), kind):
        if not line.strip():
            continue
        parts.append(line[:200001])
        size += len(parts[-1]) + 1
        if size > 200000:
            break
    text = " ".join(parts)
    return {"body": text[:200000], "partial": len(text) > 200000}


class Handler(BaseHTTPRequestHandler):
    def valid_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def send(self, data, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.valid_host() or self.path not in ASSETS:
            return self.send_error(404)
        name, mime = ASSETS[self.path]
        data = (ROOT / name).read_bytes()
        if name == "index.html":
            data = data.replace(b'lang="ko"', b'lang="ko" data-parser="on"')
            data = data.replace(b"connect-src 'none'", b"connect-src 'self'")
        self.send(data, mime)

    def do_POST(self):
        if not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.send_error(403)
        if self.path not in ("/read/pdf", "/read/docx", "/read/xlsx"):
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= LIMIT:
                return self.send_error(413)
            result = extract(self.rfile.read(length), self.path.split("/")[-1])
        except Exception:
            return self.send_error(422)
        self.send(json.dumps(result, ensure_ascii=False).encode(), "application/json")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8765), Handler) as server:
        url = "http://127.0.0.1:8765/"
        print(url, "Ctrl+C to stop")
        webbrowser.open(url)
        server.serve_forever()
