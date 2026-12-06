"""Read and validate per-app Excel dashboard workbooks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import os
from pathlib import Path
import re

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

Cell = str | float | int | bool | datetime | None

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_ALLOWED_TYPES = {"line", "bar", "pie", "stat", "table"}


@dataclass
class Sheet:
    name: str
    headers: list[str]
    rows: list[dict[str, Cell]]
    numeric: set[str]
    dates: set[str]


@dataclass
class ChartSpec:
    chart: str
    title: str
    sheet: str
    type: str | None
    x: str | None
    y: list[str]
    sort_by: str | None
    sort_dir: str
    top_n: int | None
    unit: str


@dataclass
class Workbook:
    sheets: dict[str, Sheet]
    charts: list[ChartSpec]
    warnings: list[str]


class WorkbookError(ValueError):
    """Raised when an Excel workbook cannot be read or exceeds safety limits."""


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.strip().lower()).strip("-")


def _normalize_headers(raw_headers: list[object]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for idx, val in enumerate(raw_headers, start=1):
        base = str(val).strip() if val is not None else ""
        if not base:
            base = f"column_{idx}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        out.append(base if count == 1 else f"{base}_{count}")
    return out


def _coerce_cell(val: object) -> Cell:
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    if isinstance(val, date):
        return datetime(val.year, val.month, val.day, tzinfo=timezone.utc)
    text = str(val).strip()
    if not text:
        return None
    if _ISO_DATE_RE.match(text):
        try:
            if len(text) == 10:
                d = date.fromisoformat(text)
                return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except ValueError:
            return text
    return text


def _format_bytes_limit(max_bytes: int) -> str:
    return "over 10 MB" if max_bytes == 10_000_000 else f"over {max_bytes} bytes"


def read_workbook(
    path: Path,
    *,
    max_bytes: int = 10_000_000,
    max_rows: int = 50_000,
    max_sheets: int = 20,
    max_charts: int = 50,
) -> Workbook:
    """Parse an .xlsx workbook into normalized sheets, chart specs, and warnings."""
    if path.suffix.lower() != ".xlsx":
        raise WorkbookError("only .xlsx files are read")

    try:
        size = path.stat().st_size
    except OSError as exc:
        raise WorkbookError(f"cannot read {path.name}: {exc}") from exc

    if size > max_bytes:
        raise WorkbookError(_format_bytes_limit(max_bytes))

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise WorkbookError(f"cannot read {path.name}: {exc}") from exc

    try:
        if len(wb.sheetnames) > max_sheets:
            raise WorkbookError(f"over {max_sheets} sheets")

        sheets: dict[str, Sheet] = {}
        none_coords: list[tuple[str, int, int]] = []
        charts_raw_rows: list[list[object]] = []

        for sname in wb.sheetnames:
            ws = wb[sname]
            raw_rows = list(ws.iter_rows(values_only=True))
            if sname == "_charts":
                charts_raw_rows = [list(r) for r in raw_rows]
                continue
            if sname.startswith("_"):
                continue
            if not raw_rows:
                sheets[sname] = Sheet(name=sname, headers=[], rows=[], numeric=set(), dates=set())
                continue

            headers = _normalize_headers(list(raw_rows[0]))
            data_rows = raw_rows[1:]
            if len(data_rows) > max_rows:
                raise WorkbookError(f"over {max_rows} rows")

            parsed_rows: list[dict[str, Cell]] = []
            for r_idx, raw_row in enumerate(data_rows, start=2):
                row_dict: dict[str, Cell] = {}
                for c_idx, h in enumerate(headers, start=1):
                    raw_val = raw_row[c_idx - 1] if c_idx - 1 < len(raw_row) else None
                    if raw_val is None:
                        none_coords.append((sname, r_idx, c_idx))
                    row_dict[h] = _coerce_cell(raw_val)
                if any(v is not None for v in row_dict.values()):
                    parsed_rows.append(row_dict)

            numeric_cols: set[str] = set()
            date_cols: set[str] = set()
            for h in headers:
                vals = [r[h] for r in parsed_rows if r[h] is not None]
                if not vals:
                    continue
                if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                    numeric_cols.add(h)
                elif all(isinstance(v, datetime) for v in vals):
                    date_cols.add(h)

            sheets[sname] = Sheet(
                name=sname,
                headers=headers,
                rows=parsed_rows,
                numeric=numeric_cols,
                dates=date_cols,
            )
    finally:
        wb.close()

    warnings: list[str] = []
    if none_coords:
        try:
            wb_formulas = load_workbook(path, read_only=True, data_only=False)
            try:
                by_sheet: dict[str, list[tuple[int, int]]] = {}
                for sname, r_idx, c_idx in none_coords:
                    by_sheet.setdefault(sname, []).append((r_idx, c_idx))
                for sname, coords in by_sheet.items():
                    ws_f = wb_formulas[sname]
                    wanted_rows = {r for r, _ in coords}
                    max_r = max(wanted_rows)
                    rows_cache: dict[int, tuple[object, ...]] = {}
                    for r_idx, row_vals in enumerate(ws_f.iter_rows(values_only=True), start=1):
                        if r_idx in wanted_rows:
                            rows_cache[r_idx] = row_vals
                        if r_idx >= max_r:
                            break
                    for r_idx, c_idx in coords:
                        row_vals = rows_cache.get(r_idx, ())
                        raw_f = row_vals[c_idx - 1] if c_idx - 1 < len(row_vals) else None
                        if isinstance(raw_f, str) and raw_f.startswith("="):
                            col_letter = get_column_letter(c_idx)
                            warnings.append(f"formula without saved value in {sname}!{col_letter}{r_idx}")
            finally:
                wb_formulas.close()
        except Exception:
            pass

    charts: list[ChartSpec] = []
    named_sheets: set[str] = set()
    if charts_raw_rows:
        ch_headers = [str(h).strip().lower() if h is not None else "" for h in charts_raw_rows[0]]
        for r_idx, raw_row in enumerate(charts_raw_rows[1:], start=2):
            if not any(v is not None and str(v).strip() != "" for v in raw_row):
                continue
            row_map = {
                ch_headers[i]: (raw_row[i] if i < len(raw_row) else None)
                for i in range(len(ch_headers))
                if ch_headers[i]
            }
            chart_raw = str(row_map.get("chart") or "").strip()
            chart_id = _slug(chart_raw)
            sheet_name = str(row_map.get("sheet") or "").strip()
            if not chart_id:
                warnings.append(f"_charts row {r_idx}: missing chart id")
                continue
            if sheet_name not in sheets:
                warnings.append(f"_charts row {r_idx}: unknown sheet '{sheet_name}'")
                continue

            ctype_raw = str(row_map.get("type") or "").strip().lower()
            if ctype_raw and ctype_raw not in _ALLOWED_TYPES:
                warnings.append(f"_charts row {r_idx}: invalid type '{ctype_raw}'")
                continue
            ctype = ctype_raw or None

            sort_dir_raw = str(row_map.get("sort_dir") or "desc").strip().lower()
            if sort_dir_raw not in ("asc", "desc"):
                warnings.append(f"_charts row {r_idx}: invalid sort_dir '{sort_dir_raw}'")
                continue

            top_n_val = row_map.get("top_n")
            top_n: int | None = None
            if top_n_val is not None and str(top_n_val).strip() != "":
                try:
                    top_n_int = int(top_n_val)  # type: ignore[arg-type]
                    if top_n_int < 1 or top_n_int > 500:
                        warnings.append(f"_charts row {r_idx}: top_n must be between 1 and 500")
                        continue
                    top_n = top_n_int
                except (TypeError, ValueError):
                    warnings.append(f"_charts row {r_idx}: invalid top_n '{top_n_val}'")
                    continue

            y_raw = str(row_map.get("y") or "").strip()
            y_cols = [p.strip() for p in y_raw.split(",") if p.strip()] if y_raw else []
            title = str(row_map.get("title") or "").strip() or sheet_name
            x_col = str(row_map.get("x") or "").strip() or None
            sort_by = str(row_map.get("sort_by") or "").strip() or None
            unit = str(row_map.get("unit") or "").strip()

            charts.append(
                ChartSpec(
                    chart=chart_id,
                    title=title,
                    sheet=sheet_name,
                    type=ctype,
                    x=x_col,
                    y=y_cols,
                    sort_by=sort_by,
                    sort_dir=sort_dir_raw,
                    top_n=top_n,
                    unit=unit,
                )
            )
            named_sheets.add(sheet_name)
            if len(charts) > max_charts:
                raise WorkbookError(f"over {max_charts} charts")

    for sname in sheets:
        if sname not in named_sheets:
            charts.append(
                ChartSpec(
                    chart=_slug(sname) or "chart",
                    title=sname,
                    sheet=sname,
                    type=None,
                    x=None,
                    y=[],
                    sort_by=None,
                    sort_dir="desc",
                    top_n=None,
                    unit="",
                )
            )
            if len(charts) > max_charts:
                raise WorkbookError(f"over {max_charts} charts")

    return Workbook(sheets=sheets, charts=charts, warnings=warnings)


_DEFAULT_COLUMNS_FILE = Path(__file__).resolve().parents[3] / "config" / "excel-visible-columns.txt"


def load_visible_columns(config_path: Path | None = None, app_id: str | None = None) -> list[str]:
    """Read visible/allowed column names from config/excel-visible-columns.txt."""
    env_override = os.environ.get("SENTINEL_EXCEL_VISIBLE_COLUMNS_FILE")
    path = config_path or (Path(env_override) if env_override else _DEFAULT_COLUMNS_FILE)
    if not path.exists() or not path.is_file():
        return []
    sections: dict[str, list[str]] = {"default": []}
    current = "default"
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().lower() or "default"
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    if app_id:
        app_cols = sections.get(app_id.strip().lower())
        if app_cols:
            return app_cols
    return sections.get("default", [])


def filter_sheet_columns(sheet: Sheet, allowed: list[str]) -> Sheet:
    """Restrict a Sheet to only the configured visible columns when allowed is non-empty."""
    if not allowed:
        return sheet
    allowed_set = set(allowed)
    # Preserve 'env' if present so PROD/STG row filtering still works.
    keep_headers = [h for h in sheet.headers if h in allowed_set or h == "env"]
    if not keep_headers:
        return sheet
    keep_set = set(keep_headers)
    filtered_rows = [{k: v for k, v in row.items() if k in keep_set} for row in sheet.rows]
    return Sheet(
        name=sheet.name,
        headers=keep_headers,
        rows=filtered_rows,
        numeric=sheet.numeric & keep_set,
        dates=sheet.dates & keep_set,
    )
