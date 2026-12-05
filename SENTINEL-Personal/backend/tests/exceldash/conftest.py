from pathlib import Path
from openpyxl import Workbook


def make_workbook(tmp_path: Path, name: str, sheets: dict[str, list[list]]) -> Path:
    """Create an .xlsx workbook at `tmp_path / name` with the given sheets and rows."""
    wb = Workbook()
    first = True
    for sheet_name, rows in sheets.items():
        if first:
            ws = wb.active
            ws.title = sheet_name
            first = False
        else:
            ws = wb.create_sheet(title=sheet_name)
        for row in rows:
            ws.append(row)
    out = tmp_path / name
    wb.save(out)
    return out
