"""Locally configured templates and line-level checks. No external calls."""

import csv, re
from io import BytesIO, StringIO
from zipfile import ZipFile
from decimal import Decimal
from datetime import date
from docx import Document
from openpyxl import load_workbook


def safe_zip(raw):
    with ZipFile(BytesIO(raw)) as z:
        if sum(f.file_size for f in z.infolist()) > 32 * 1024**2:
            raise ValueError


def put(sheet, addr, value):
    sheet[addr] = value
    if isinstance(value, str):
        sheet[addr].data_type = "s"


def output(book):
    out = BytesIO()
    book.save(out)
    out.seek(0)
    return out


def order(template, items, supplier):
    if len(items) > 2:
        raise ValueError("발주서 양식은 2개 품목까지 지원합니다.")
    book = load_workbook(template, keep_links=False)
    s = book["발주서"]
    total = 0
    if "수량" not in str(s["G20"].value):
        raise ValueError("발주서 기본양식을 확인하세요.")
    # Original ITNB template combines two line totals into one vertical cell.
    if "K21:L22" in {str(r) for r in s.merged_cells.ranges}:
        s.unmerge_cells("K21:L22")
        for line in (21, 22):
            s.merge_cells(f"K{line}:L{line}")
        from copy import copy

        s["K22"]._style = copy(s["K21"]._style)
    for i in (21, 22):
        for col in "CGHK":
            put(s, col + str(i), None)
    for i, x in enumerate(items, 21):
        amount = x["수량"] * x["매입가"]
        total += amount
        for col, val in zip("CGHK", (x["모델·규격"], x["수량"], x["매입가"], amount)):
            put(s, col + str(i), val)
    vat = (total + 5) // 10
    for k, v in {
        "B4": "발주일 " + str(date.today()),
        "C7": supplier,
        "D18": total,
        "F18": vat,
        "K18": total + vat,
    }.items():
        put(s, k, v)
    return output(book)


def custom(template, project, items):
    book = load_workbook(template, keep_links=False)
    sheet = book.active
    total = sum(x["판매가"] * x["수량"] for x in items)
    tax = (total + 5) // 10
    fields = {
        "고객사": project["고객사"],
        "사업명": project["사업명"],
        "공급가액": total,
        "부가세": tax,
        "합계": total + tax,
        "작성일": str(date.today()),
    }
    required = {"고객사", "합계"}
    for i, x in enumerate(items, 1):
        for label, value in (
            ("모델", x["모델·규격"]),
            ("수량", x["수량"]),
            ("단가", x["판매가"]),
            ("금액", x["판매가"] * x["수량"]),
        ):
            fields[label + str(i)] = value
            required.add(label + str(i))
    for row in sheet:
        for cell in row:
            v = cell.value
            if isinstance(v, str) and v.startswith("{{") and v.endswith("}}"):
                key = v[2:-2]
                put(sheet, cell.coordinate, fields.get(key))
                required.discard(key)
    if required:
        raise ValueError("누락된 양식 칸 " + ", ".join(sorted(required)[:5]))
    return output(book)


def number(value):
    raw = str(value).strip().removesuffix("원").strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:[.]0+)?", raw):
        raise ValueError
    n = Decimal(raw.replace(",", ""))
    if not n.is_finite() or not 0 <= n <= 10**16 or n != int(n):
        raise ValueError
    return int(n)


def external(file, items, field):
    raw = file.read()
    ext = file.filename.lower().split(".")[-1]
    if ext == "csv":
        try:
            s = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            s = raw.decode("cp949")
        rows = list(csv.reader(StringIO(s)))
    else:
        safe_zip(raw)
        if ext == "docx":
            rows = [
                [c.text for c in row.cells]
                for table in Document(BytesIO(raw)).tables
                for row in table.rows
            ]
        elif ext == "xlsx":
            book = load_workbook(
                BytesIO(raw), read_only=True, data_only=False, keep_links=False
            )
            try:
                sheet = book.active
                if (sheet.max_row or 0) > 5000 or (sheet.max_column or 0) > 40:
                    raise ValueError
                if (
                    sheet.title == "발주서"
                    and "수량" in str(sheet["G20"].value)
                    and "상세내역" in "".join(str(sheet["C20"].value).split())
                ):
                    if field != "매입가":
                        return ["ITNB 발주서는 매입가를 선택하세요."]
                    total = sum(x["수량"] * x[field] for x in items)
                    tax = (total + 5) // 10
                    errors = [
                        f"{a} 합계 확인"
                        for a, n in (("D18", total), ("F18", tax), ("K18", total + tax))
                        if sheet[a].value != n
                    ]
                    expected = [
                        (x["모델·규격"], x["수량"], x[field], x[field] * x["수량"])
                        for x in items
                    ]
                    for r in [21, 22]:
                        entry = tuple(sheet[c + str(r)].value for c in "CGHK")
                        if all(v is None for v in entry):
                            continue
                        if entry not in expected:
                            errors.append(f"{r}행 품목·수량·금액 확인")
                        else:
                            expected.remove(entry)
                    return errors + ["누락 또는 변경 " + x[0] for x in expected]
                rows = list(
                    book.active.iter_rows(max_row=5001, max_col=40, values_only=True)
                )
            finally:
                book.close()
        else:
            raise ValueError
    if not rows or len(rows) > 5000:
        raise ValueError
    aliases = [
        ("모델", "모델·규격", "품명", "품목", "제품명", "상세내역"),
        ("수량", "qty"),
        ("단가", field, field.replace("가", "단가")),
        ("금액", "공급가액", "합계"),
    ]
    normalize = lambda v: "".join(str(v).lower().split())
    idx = None
    issues = []
    expected = [(normalize(x["모델·규격"]), x["수량"], x[field]) for x in items]
    for i, row in enumerate(rows, 1):
        vals = [normalize(v).split("(")[0] for v in row]
        if idx is None:
            indices = [
                next((j for j, v in enumerate(vals) if v in names), None)
                for names in aliases
            ]
            if None not in indices[:3]:
                idx = indices
            continue

        def get(n):
            return row[idx[n]] if idx[n] is not None and idx[n] < len(row) else None

        if not any(get(j) not in ("", None) for j in range(4)):
            continue
        try:
            model = normalize(get(0))
            qty, price = number(get(1)), number(get(2))
            if get(3) not in (None, "") and number(get(3)) != qty * price:
                issues.append(f"{i}행 금액 오류")
            if (model, qty, price) in expected:
                expected.remove((model, qty, price))
            else:
                issues.append(f"{i}행 품목·수량·단가 불일치")
        except ArithmeticError:
            issues.append(f"{i}행 숫자 확인 필요")
        except ValueError:
            issues.append(f"{i}행 숫자 확인 필요")
    if idx is None:
        raise ValueError
    return issues + [f"누락 또는 변경 · {m[:35]} {q}개" for m, q, _ in expected]


def example_template(path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    book = Workbook()
    sheet = book.active
    sheet.title = "견적서"
    sheet.sheet_view.showGridLines = False
    sheet.append(["ITNB   /   견적서", None, None, "{{작성일}}"])
    sheet.append(["{{고객사}}", "{{사업명}}"])
    sheet.append(["모델·규격", "수량", "판매 단가", "공급가액"])
    for i in range(1, 21):
        sheet.append(
            ["{{" + field + str(i) + "}}" for field in ("모델", "수량", "단가", "금액")]
        )
    for field in ("공급가액", "부가세", "합계"):
        sheet.append([field, None, None, "{{" + field + "}}"])
    for col, width in zip("ABCD", (36, 20, 20, 22)):
        sheet.column_dimensions[col].width = width
    for row in sheet:
        sheet.row_dimensions[row[0].row].height = 22
        for c in row:
            header = c.row in (1, 3, 26)
            c.font = Font(
                name="맑은 고딕", bold=header, color="FFFFFF" if header else "153F55"
            )
            c.fill = PatternFill(
                "solid",
                fgColor=(
                    "153F55" if header else ("EFF8F7" if c.row % 2 == 0 else "FFFFFF")
                ),
            )
            c.alignment = Alignment(vertical="center")
            if c.column > 1 and c.row > 3:
                c.number_format = "#,##0"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1
    book.save(path)


if __name__ == "__main__":
    from pathlib import Path

    target = Path("ITNB_quote.xlsx")
    if target.exists():
        raise SystemExit("이미 ITNB_quote.xlsx 파일이 있습니다.")
    example_template(target)
