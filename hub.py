"""Loopback-only, in-memory document text extractor for trusted local files."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

ROOT = Path(__file__).parent
LIMIT = 12 * 1024 * 1024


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
