from pathlib import Path
from io import BytesIO
from datetime import datetime
from threading import Thread
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from hub import extract, LIMIT


def quotation(p, items):
    book = Workbook()
    ws = book.active
    ws.title = "견적서"
    ws.append(["ITNB   |   견적서", p["고객사"], p["사업명"]])
    ws.append(["모델·규격", "수량", "판매 단가", "공급가액"])
    total = 0
    for x in items:
        amount = x["수량"] * x["판매가"]
        total += amount
        ws.append([x["모델·규격"], x["수량"], x["판매가"], amount])
    tax = (total + 5) // 10
    ws.append(["공급가액", None, None, total])
    ws.append(["부가세", None, None, tax])
    ws.append(["합계", None, None, total + tax])
    for col, width in zip("ABCD", [42, 24, 34, 24]):
        ws.column_dimensions[col].width = width
    for row in ws:
        for cell in row:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            if isinstance(cell.value, int):
                cell.number_format = "#,##0"
            if cell.row in (1, 2, ws.max_row):
                cell.fill = PatternFill("solid", fgColor="153F55")
                cell.font = Font(color="FFFFFF", bold=True)
    out = BytesIO()
    book.save(out)
    out.seek(0)
    return out


def compare(raw, expected):
    with ZipFile(BytesIO(raw)) as z:
        if sum(f.file_size for f in z.infolist()) > 32 * 1024**2:
            raise ValueError
    a = load_workbook(BytesIO(raw), read_only=True, data_only=False)
    b = load_workbook(expected)
    issues = []
    try:
        if a.sheetnames != b.sheetnames:
            raise ValueError
        sheet = a.active
        if (sheet.max_row or 0) > 5000 or (sheet.max_column or 0) > 32:
            raise ValueError
        sheet.reset_dimensions()
        count = 0
        for row in sheet.iter_rows(max_col=5):
            count += 1
            if count > b.active.max_row:
                raise ValueError
            for j, cell in enumerate(row, 1):
                ref = b.active.cell(count, j)
                if cell.value != ref.value or cell.data_type in ("f","b"):
                    issues.append(
                        f"{ref.coordinate} 기준값 {ref.value} / 입력값 {str(cell.value)[:60]}"
                    )
        if count != b.active.max_row:
            issues.append("누락된 행이 있습니다.")
        return issues
    finally:
        a.close()


class Archive:
    def __init__(self, folder):
        self.folder = Path(folder) if folder else None
        self.state = ([], "HUB_NAS 경로 미설정")

    def scan(self):
        root = self.folder.resolve(strict=True)
        rows = []
        budget = 8_000_000
        errors = 0
        for path in root.rglob("*"):
            if len(rows) >= 3000:
                break
            rel = path.relative_to(root)
            if any(s.startswith((".", "~$", "#", "@")) for s in rel.parts):
                continue
            try:
                if not path.is_file() or not path.resolve().is_relative_to(root):
                    continue
                body = ""
                kind = path.suffix.lower()[1:]
                if (
                    budget > 0
                    and path.stat().st_size <= LIMIT
                    and kind in ("pdf", "docx", "xlsx", "txt", "csv")
                ):
                    with path.open("rb") as f:
                        raw = f.read(LIMIT + 1)
                    if len(raw) > LIMIT:
                        continue
                    if kind in ("txt", "csv"):
                        try:
                            body = raw.decode("utf-8-sig")
                        except UnicodeError:
                            body = raw.decode("cp949", errors="replace")
                    else:
                        body = extract(raw, kind)["body"]
                    body = body[: min(budget, 200000)]
                    budget -= len(body)
            except Exception:
                errors += 1
                continue
            rows.append((str(rel), body))
        self.state = (
            rows,
            f"{datetime.now():%m/%d %H:%M} · {len(rows)}건 · 읽기 실패 {errors}건"
            + (" · 일부만 색인" if len(rows) >= 3000 or budget <= 0 else ""),
        )

    def start(self):
        if not self.folder:
            return
        self.state = ([], "색인 중")

        def run():
            import time

            while True:
                try:
                    self.scan()
                except Exception:
                    self.state = ([], "폴더 연결 및 읽기 권한을 확인하세요")
                time.sleep(900)

        Thread(target=run, daemon=True).start()
