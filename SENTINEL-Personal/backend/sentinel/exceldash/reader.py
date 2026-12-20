"""Read and validate per-app Excel dashboard workbooks."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import csv
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any, Callable

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

Cell = str | float | int | bool | datetime | None

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_ALLOWED_TYPES = {"line", "bar", "pie", "donut", "stat", "table"}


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


@dataclass
class SheetMeta:
    name: str
    slug: str
    headers: list[str]
    numeric: set[str]
    dates: set[str]
    row_count: int
    parquet_file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "slug": self.slug,
            "headers": list(self.headers),
            "numeric": sorted(self.numeric),
            "dates": sorted(self.dates),
            "row_count": self.row_count,
            "parquet_file": self.parquet_file,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "SheetMeta":
        return cls(
            name=str(raw["name"]),
            slug=str(raw["slug"]),
            headers=list(raw.get("headers") or []),
            numeric=set(raw.get("numeric") or []),
            dates=set(raw.get("dates") or []),
            row_count=int(raw.get("row_count") or 0),
            parquet_file=raw.get("parquet_file"),
        )


@dataclass
class WorkbookMeta:
    sheets: dict[str, SheetMeta]
    charts: list[ChartSpec]
    warnings: list[str]
    source_mtime_ns: int
    source_size: int
    built_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_mtime_ns": self.source_mtime_ns,
            "source_size": self.source_size,
            "built_at": self.built_at,
            "warnings": list(self.warnings),
            "sheets": {k: v.to_dict() for k, v in self.sheets.items()},
            "charts": [
                {
                    "chart": c.chart,
                    "title": c.title,
                    "sheet": c.sheet,
                    "type": c.type,
                    "x": c.x,
                    "y": list(c.y),
                    "sort_by": c.sort_by,
                    "sort_dir": c.sort_dir,
                    "top_n": c.top_n,
                    "unit": c.unit,
                }
                for c in self.charts
            ],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkbookMeta":
        sheets = {k: SheetMeta.from_dict(v) for k, v in (raw.get("sheets") or {}).items()}
        charts = [
            ChartSpec(
                chart=str(c["chart"]),
                title=str(c["title"]),
                sheet=str(c["sheet"]),
                type=c.get("type"),
                x=c.get("x"),
                y=list(c.get("y") or []),
                sort_by=c.get("sort_by"),
                sort_dir=str(c.get("sort_dir") or "desc"),
                top_n=c.get("top_n"),
                unit=str(c.get("unit") or ""),
            )
            for c in (raw.get("charts") or [])
        ]
        return cls(
            sheets=sheets,
            charts=charts,
            warnings=list(raw.get("warnings") or []),
            source_mtime_ns=int(raw.get("source_mtime_ns") or 0),
            source_size=int(raw.get("source_size") or 0),
            built_at=str(raw.get("built_at") or ""),
        )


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


_BATCH_SIZE = 50_000
_MAX_FORMULA_SAMPLE = 20


def _parse_charts_rows(
    charts_raw_rows: list[list[object]],
    valid_sheets: set[str],
    max_charts: int,
    warnings: list[str],
) -> list[ChartSpec]:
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
            if sheet_name not in valid_sheets:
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

    for sname in valid_sheets:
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
    return charts


def _arrow_type_from_flags(flags: dict[str, bool]) -> pa.DataType:
    if flags["other"]:
        return pa.string()
    if flags["date"]:
        if flags["int"] or flags["float"]:
            return pa.string()
        return pa.timestamp("us", tz="UTC")
    if flags["float"]:
        return pa.float64()
    if flags["int"]:
        return pa.int64()
    return pa.string()


def _to_arrow_array(values: list[Cell], dtype: pa.DataType) -> pa.Array:
    if pa.types.is_string(dtype):
        out: list[str | None] = []
        for v in values:
            if v is None:
                out.append(None)
            elif isinstance(v, datetime):
                dt = v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
                out.append(dt.isoformat().replace("+00:00", "Z"))
            else:
                out.append(str(v))
        return pa.array(out, type=pa.string())
    if pa.types.is_float64(dtype):
        return pa.array([float(v) if v is not None else None for v in values], type=pa.float64())
    if pa.types.is_int64(dtype):
        return pa.array([int(v) if v is not None else None for v in values], type=pa.int64())
    return pa.array(values, type=dtype)


def _cast_existing_parquet(parquet_path: Path, target_schema: pa.Schema) -> pa.Table:
    """Read the rows written so far and return them cast to the widened schema.

    The caller re-opens the writer on the same path and writes this table first, so no
    earlier batch is lost when a column changes type (for example numbers, then text).
    """
    tbl = pq.read_table(parquet_path, memory_map=False)
    cols = []
    for field_spec in target_schema:
        col = tbl[field_spec.name]
        if col.type == field_spec.type:
            cols.append(col)
        elif pa.types.is_string(field_spec.type):
            py_vals = col.to_pylist()
            cols.append(_to_arrow_array(py_vals, pa.string()))
        else:
            cols.append(col.cast(field_spec.type))
    return pa.table(cols, schema=target_schema)


def _convert_csv(
    csv_path: Path,
    cache_dir: Path,
    *,
    max_rows: int = 5_000_000,
    source_mtime_ns: int | None = None,
    source_size: int | None = None,
    progress_cb: Callable[[int], None] | None = None,
) -> WorkbookMeta:
    """Convert a .csv report into a single-sheet ('data') Parquet cache directory."""
    try:
        st = csv_path.stat()
    except OSError as exc:
        raise WorkbookError(f"cannot read {csv_path.name}: {exc}") from exc

    mtime_ns = st.st_mtime_ns if source_mtime_ns is None else source_mtime_ns
    size = st.st_size if source_size is None else source_size

    staging_dir = cache_dir.parent / f"{cache_dir.name}.building"
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            raw_headers = next(reader, None)
            if not raw_headers:
                raise WorkbookError(f"CSV file {csv_path.name} is empty")
            headers = _normalize_headers(list(raw_headers))
            rows_buf: dict[str, list[Cell]] = {h: [] for h in headers}
            numeric_ok: dict[str, bool] = {h: False for h in headers}
            has_any_val: dict[str, bool] = {h: False for h in headers}
            date_ok: dict[str, bool] = {h: False for h in headers}
            row_count = 0

            for raw_row in reader:
                if not any(c is not None and str(c).strip() != "" for c in raw_row):
                    continue
                row_count += 1
                if row_count > max_rows:
                    raise WorkbookError(f"over {max_rows:,} rows")
                for i, h in enumerate(headers):
                    raw_val = raw_row[i] if i < len(raw_row) else None
                    val: Cell
                    if isinstance(raw_val, str):
                        sval = raw_val.strip()
                        if sval == "":
                            val = None
                        else:
                            try:
                                val = int(sval) if re.fullmatch(r"[+-]?\d+", sval) else float(sval)
                            except ValueError:
                                val = _coerce_cell(sval)
                    else:
                        val = _coerce_cell(raw_val)
                    rows_buf[h].append(val)
                    if val is not None:
                        if not has_any_val[h]:
                            has_any_val[h] = True
                            numeric_ok[h] = isinstance(val, (int, float)) and not isinstance(val, bool)
                            date_ok[h] = isinstance(val, datetime)
                        else:
                            if numeric_ok[h] and not (isinstance(val, (int, float)) and not isinstance(val, bool)):
                                numeric_ok[h] = False
                            if date_ok[h] and not isinstance(val, datetime):
                                date_ok[h] = False
                if progress_cb and row_count % 10000 == 0:
                    progress_cb(row_count)

        cols: dict[str, pa.Array] = {}
        numeric_cols: set[str] = set()
        date_cols: set[str] = set()
        for h in headers:
            if has_any_val[h] and numeric_ok[h]:
                numeric_cols.add(h)
                cols[h] = _to_arrow_array(rows_buf[h], pa.float64())
            elif has_any_val[h] and date_ok[h]:
                date_cols.add(h)
                cols[h] = _to_arrow_array(rows_buf[h], pa.string())
            else:
                cols[h] = _to_arrow_array(rows_buf[h], pa.string())

        parquet_file = "data.parquet"
        pq.write_table(pa.table(cols), staging_dir / parquet_file)
        sheet_meta = SheetMeta(
            name="data",
            slug="data",
            headers=headers,
            numeric=numeric_cols,
            dates=date_cols,
            row_count=row_count,
            parquet_file=parquet_file,
        )
        charts: list[ChartSpec] = []
        if headers:
            x_col = next((h for h in headers if h in date_cols), headers[0])
            y_cols = [h for h in headers if h in numeric_cols][:3]
            if y_cols:
                ctype = "line" if x_col in date_cols else "bar"
                charts.append(
                    ChartSpec(
                        chart="data",
                        title=csv_path.stem.replace("-", " ").title(),
                        sheet="data",
                        type=ctype,
                        x=x_col,
                        y=y_cols,
                        sort_by=None,
                        sort_dir="asc" if ctype == "line" else "desc",
                        top_n=None,
                        unit="",
                    )
                )
            charts.append(
                ChartSpec(
                    chart="data-table",
                    title=f"{csv_path.stem} (rows)",
                    sheet="data",
                    type="table",
                    x=None,
                    y=[],
                    sort_by=None,
                    sort_dir="desc",
                    top_n=50,
                    unit="",
                )
            )
        meta = WorkbookMeta(
            sheets={"data": sheet_meta},
            charts=charts,
            warnings=[],
            source_mtime_ns=mtime_ns,
            source_size=size,
            built_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        )
        (staging_dir / "meta.json").write_text(json.dumps(meta.to_dict()), encoding="utf-8")
        old_dir = cache_dir.parent / f"{cache_dir.name}.old"
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        if cache_dir.exists():
            cache_dir.replace(old_dir)
        staging_dir.replace(cache_dir)
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
        if progress_cb:
            progress_cb(row_count)
        return meta
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def convert_workbook(
    xlsx_path: Path,
    cache_dir: Path,
    *,
    max_rows: int = 5_000_000,
    max_sheets: int = 20,
    max_charts: int = 50,
    source_mtime_ns: int | None = None,
    source_size: int | None = None,
    progress_cb: Callable[[int], None] | None = None,
) -> WorkbookMeta:
    """Stream an .xlsx or .csv file into a columnar Parquet cache directory."""
    lower_name = xlsx_path.name.lower()
    if lower_name.endswith(".csv") or lower_name.endswith(".csv.uploading"):
        return _convert_csv(
            xlsx_path,
            cache_dir,
            max_rows=max_rows,
            source_mtime_ns=source_mtime_ns,
            source_size=source_size,
            progress_cb=progress_cb,
        )
    if not (lower_name.endswith(".xlsx") or lower_name.endswith(".xlsx.uploading")):
        raise WorkbookError("only .xlsx and .csv files are read")

    try:
        st = xlsx_path.stat()
    except OSError as exc:
        raise WorkbookError(f"cannot read {xlsx_path.name}: {exc}") from exc

    mtime_ns = st.st_mtime_ns if source_mtime_ns is None else source_mtime_ns
    size = st.st_size if source_size is None else source_size

    staging_dir = cache_dir.parent / f"{cache_dir.name}.building"
    if staging_dir.exists():
        shutil.rmtree(staging_dir, ignore_errors=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        wb_fh = xlsx_path.open("rb")
        try:
            wb = load_workbook(wb_fh, read_only=True, data_only=True)
        except Exception as exc:
            wb_fh.close()
            raise WorkbookError(f"cannot read {xlsx_path.name}: {exc}") from exc

        sheets_meta: dict[str, SheetMeta] = {}
        none_coords_sample: list[tuple[str, int, int]] = []
        none_total_count = 0
        charts_raw_rows: list[list[object]] = []
        used_slugs: set[str] = set()
        total_rows_written = 0

        try:
            if len(wb.sheetnames) > max_sheets:
                raise WorkbookError(f"over {max_sheets} sheets")

            for sname in wb.sheetnames:
                ws = wb[sname]
                row_iter = ws.iter_rows(values_only=True)

                if sname == "_charts":
                    charts_raw_rows = [list(r) for r in row_iter]
                    continue
                if sname.startswith("_"):
                    continue

                first_row = next(row_iter, None)
                if first_row is None:
                    sheets_meta[sname] = SheetMeta(
                        name=sname,
                        slug=_slug(sname) or "sheet",
                        headers=[],
                        numeric=set(),
                        dates=set(),
                        row_count=0,
                        parquet_file=None,
                    )
                    continue

                headers = _normalize_headers(list(first_row))
                base_slug = _slug(sname) or "sheet"
                sheet_slug = base_slug
                suffix_n = 2
                while sheet_slug in used_slugs:
                    sheet_slug = f"{base_slug}-{suffix_n}"
                    suffix_n += 1
                used_slugs.add(sheet_slug)

                parquet_name = f"{sheet_slug}.parquet"
                parquet_path = staging_dir / parquet_name
                col_flags: list[dict[str, bool]] = [
                    {"int": False, "float": False, "date": False, "other": False}
                    for _ in headers
                ]
                batch_cols: list[list[Cell]] = [[] for _ in headers]
                batch_len = 0
                sheet_rows = 0
                writer: pq.ParquetWriter | None = None
                writer_schema: pa.Schema | None = None

                def flush_batch() -> None:
                    nonlocal batch_cols, batch_len, writer, writer_schema, total_rows_written
                    if batch_len == 0:
                        return
                    target_schema = pa.schema(
                        [pa.field(h, _arrow_type_from_flags(col_flags[i])) for i, h in enumerate(headers)]
                    )
                    if writer is not None and writer_schema != target_schema:
                        writer.close()
                        writer = None
                        earlier_rows = _cast_existing_parquet(parquet_path, target_schema)
                        writer = pq.ParquetWriter(parquet_path, target_schema, compression="snappy")
                        writer_schema = target_schema
                        writer.write_table(earlier_rows)
                        del earlier_rows
                    elif writer is None:
                        writer = pq.ParquetWriter(parquet_path, target_schema, compression="snappy")
                        writer_schema = target_schema

                    arrays = [_to_arrow_array(batch_cols[i], target_schema[i].type) for i in range(len(headers))]
                    writer.write_table(pa.table(arrays, schema=target_schema))
                    total_rows_written += batch_len
                    batch_cols = [[] for _ in headers]
                    batch_len = 0
                    if progress_cb is not None:
                        progress_cb(total_rows_written)

                try:
                    for r_idx, raw_row in enumerate(row_iter, start=2):
                        coerced_vals: list[Cell] = []
                        has_non_none = False
                        for c_idx in range(len(headers)):
                            raw_val = raw_row[c_idx] if c_idx < len(raw_row) else None
                            if raw_val is None:
                                none_total_count += 1
                                if len(none_coords_sample) < _MAX_FORMULA_SAMPLE:
                                    none_coords_sample.append((sname, r_idx, c_idx + 1))
                            cv = _coerce_cell(raw_val)
                            coerced_vals.append(cv)
                            if cv is not None:
                                has_non_none = True

                        if not has_non_none:
                            continue

                        sheet_rows += 1
                        if sheet_rows > max_rows:
                            raise WorkbookError(f"over {max_rows} rows (setting excel_max_rows)")

                        for i, cv in enumerate(coerced_vals):
                            batch_cols[i].append(cv)
                            if cv is None:
                                continue
                            f = col_flags[i]
                            if isinstance(cv, bool):
                                f["other"] = True
                            elif isinstance(cv, int):
                                f["int"] = True
                            elif isinstance(cv, float):
                                f["float"] = True
                            elif isinstance(cv, datetime):
                                f["date"] = True
                            else:
                                f["other"] = True

                        batch_len += 1
                        if batch_len >= _BATCH_SIZE:
                            flush_batch()

                    flush_batch()
                finally:
                    if writer is not None:
                        writer.close()

                numeric_cols: set[str] = set()
                date_cols: set[str] = set()
                for i, h in enumerate(headers):
                    f = col_flags[i]
                    if f["other"]:
                        continue
                    if f["date"] and not (f["int"] or f["float"]):
                        date_cols.add(h)
                    elif (f["int"] or f["float"]) and not f["date"]:
                        numeric_cols.add(h)

                sheets_meta[sname] = SheetMeta(
                    name=sname,
                    slug=sheet_slug,
                    headers=headers,
                    numeric=numeric_cols,
                    dates=date_cols,
                    row_count=sheet_rows,
                    parquet_file=parquet_name if sheet_rows > 0 else None,
                )
        finally:
            wb.close()
            wb_fh.close()

        warnings: list[str] = []
        if none_coords_sample:
            formula_hits = 0
            try:
                with xlsx_path.open("rb") as f_fh:
                    wb_formulas = load_workbook(f_fh, read_only=True, data_only=False)
                    try:
                        by_sheet: dict[str, list[tuple[int, int]]] = {}
                        for sname, r_idx, c_idx in none_coords_sample:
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
                                    formula_hits += 1
                    finally:
                        wb_formulas.close()
            except Exception:
                pass
            if formula_hits > 0 and none_total_count > len(none_coords_sample):
                warnings.append(f"... and {none_total_count - len(none_coords_sample)} more empty cells")

        charts = _parse_charts_rows(charts_raw_rows, set(sheets_meta), max_charts, warnings)
        meta = WorkbookMeta(
            sheets=sheets_meta,
            charts=charts,
            warnings=warnings,
            source_mtime_ns=mtime_ns,
            source_size=size,
            built_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        )
        (staging_dir / "meta.json").write_text(json.dumps(meta.to_dict()), encoding="utf-8")

        old_dir = cache_dir.parent / f"{cache_dir.name}.old"
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        if cache_dir.exists():
            cache_dir.replace(old_dir)
        staging_dir.replace(cache_dir)
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
        return meta
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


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


_DEFAULT_CHARTS_FILE = Path(__file__).resolve().parents[3] / "config" / "excel-charts.yaml"


def load_external_charts(
    app_id: str,
    sheet_names: set[str],
    config_path: Path | None = None,
    warnings: list[str] | None = None,
) -> list[ChartSpec]:
    """Load optional per-app ChartSpec entries from config/excel-charts.yaml."""
    env_override = os.environ.get("SENTINEL_EXCEL_CHARTS_FILE")
    path = config_path or (Path(env_override) if env_override else _DEFAULT_CHARTS_FILE)
    if not path.exists() or not path.is_file():
        return []
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"excel-charts.yaml could not be parsed: {exc}")
        return []
    if not isinstance(raw, dict):
        return []
    entries = raw.get(app_id.strip().lower()) or raw.get(app_id)
    if not isinstance(entries, list):
        return []
    out: list[ChartSpec] = []
    for idx, item in enumerate(entries, start=1):
        if not isinstance(item, dict):
            continue
        chart_id = _slug(str(item.get("chart") or ""))
        sheet_name = str(item.get("sheet") or "").strip()
        if not sheet_name and len(sheet_names) == 1:
            sheet_name = next(iter(sheet_names))
        if not chart_id or sheet_name not in sheet_names:
            if warnings is not None:
                warnings.append(f"excel-charts.yaml[{app_id}] #{idx}: missing chart id or unknown sheet '{sheet_name}'")
            continue
        ctype_raw = str(item.get("type") or "").strip().lower()
        if ctype_raw and ctype_raw not in _ALLOWED_TYPES:
            if warnings is not None:
                warnings.append(f"excel-charts.yaml[{app_id}] #{idx}: invalid type '{ctype_raw}'")
            continue
        raw_y = item.get("y")
        if isinstance(raw_y, list):
            y_cols = [str(v).strip() for v in raw_y if str(v).strip()]
        elif isinstance(raw_y, str) and raw_y.strip():
            y_cols = [p.strip() for p in raw_y.split(",") if p.strip()]
        else:
            y_cols = []
        top_n_raw = item.get("top_n")
        top_n = int(top_n_raw) if isinstance(top_n_raw, int) and 1 <= top_n_raw <= 500 else None
        sort_dir = str(item.get("sort_dir") or "desc").strip().lower()
        if sort_dir not in ("asc", "desc"):
            sort_dir = "desc"
        out.append(
            ChartSpec(
                chart=chart_id,
                title=str(item.get("title") or "").strip() or chart_id,
                sheet=sheet_name,
                type=ctype_raw or None,
                x=str(item.get("x")).strip() if item.get("x") else None,
                y=y_cols,
                sort_by=str(item.get("sort_by")).strip() if item.get("sort_by") else None,
                sort_dir=sort_dir,
                top_n=top_n,
                unit=str(item.get("unit") or "").strip(),
            )
        )
    return out
