"""Filter, sort, and shape parsed Excel sheet data into chart payloads."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from sentinel.exceldash.reader import Cell, ChartSpec, Sheet, SheetMeta

MAX_CHART_POINTS = 500


@dataclass
class SortChoice:
    by: str | None = None
    dir: str | None = None
    top_n: int | None = None


def _format_cell(val: Cell) -> Any:
    if isinstance(val, datetime):
        dt = val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    return val


def _format_label(val: Cell) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return str(_format_cell(val))
    return str(val)


def _num_or_none(val: Cell) -> float | int | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return val
    return None


def _sort_rows(rows: list[dict[str, Cell]], col: str, direction: str) -> list[dict[str, Cell]]:
    nums: list[tuple[float, dict[str, Cell]]] = []
    texts: list[tuple[str, dict[str, Cell]]] = []
    blanks: list[dict[str, Cell]] = []

    for r in rows:
        v = r.get(col)
        if v is None or (isinstance(v, str) and not v.strip()):
            blanks.append(r)
        elif isinstance(v, datetime):
            dt = v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
            nums.append((dt.timestamp(), r))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            nums.append((float(v), r))
        else:
            texts.append((str(v).lower(), r))

    rev = direction == "desc"
    nums.sort(key=lambda item: item[0], reverse=rev)
    texts.sort(key=lambda item: item[0], reverse=rev)
    return [r for _, r in nums] + [r for _, r in texts] + blanks


def _filter_env(sheet: Sheet, env: str | None, app_env: str) -> list[dict[str, Cell]]:
    if env is None:
        return list(sheet.rows)
    env_col = next((h for h in sheet.headers if h.lower() == "env"), None)
    if env_col is None:
        return list(sheet.rows) if app_env.lower() == env.lower() else []

    target = env.lower()
    out: list[dict[str, Cell]] = []
    for row in sheet.rows:
        raw = row.get(env_col)
        val = str(raw).strip().lower() if raw is not None else ""
        if not val:
            val = app_env.lower()
        if val == "all" or val == target:
            out.append(row)
    return out


def build_chart(
    spec: ChartSpec,
    sheet: Sheet,
    choice: SortChoice,
    env: str | None,
    app_env: str,
) -> dict[str, Any]:
    """Shape a ChartSpec + Sheet into the JSON payload expected by the UI."""
    warnings: list[str] = []
    filtered = _filter_env(sheet, env, app_env)
    rows_total = len(filtered)

    x_col = spec.x if (spec.x and spec.x in sheet.headers) else (sheet.headers[0] if sheet.headers else None)
    chart_type = spec.type or ("line" if (x_col and x_col in sheet.dates) else "bar")

    y_cols = [c for c in spec.y if c in sheet.headers] if spec.y else [
        h for h in sheet.headers if h in sheet.numeric and h != x_col
    ]
    if chart_type == "pie" and len(y_cols) > 1:
        y_cols = y_cols[:1]

    sort_by: str | None = spec.sort_by if (spec.sort_by and spec.sort_by in sheet.headers) else None
    if choice.by is not None:
        if choice.by in sheet.headers:
            sort_by = choice.by
        elif choice.by != "":
            warnings.append(f"unknown sort column '{choice.by}'")

    sort_dir = choice.dir if choice.dir in ("asc", "desc") else spec.sort_dir
    if sort_dir not in ("asc", "desc"):
        sort_dir = "desc"

    ordered = _sort_rows(filtered, sort_by, sort_dir) if sort_by else list(filtered)

    raw_top_n = choice.top_n if choice.top_n is not None else spec.top_n
    limit = MAX_CHART_POINTS if raw_top_n is None else max(1, min(int(raw_top_n), MAX_CHART_POINTS))
    kept = ordered[:limit]

    if chart_type == "line" and x_col and x_col in sheet.dates:
        kept = _sort_rows(kept, x_col, "asc")

    series_rows = kept[:1] if chart_type == "stat" else kept
    labels = [_format_label(r.get(x_col)) if x_col else "" for r in kept]
    series = [
        {"name": col, "values": [_num_or_none(r.get(col)) for r in series_rows]}
        for col in y_cols
    ]

    payload: dict[str, Any] = {
        "chart": spec.chart,
        "title": spec.title,
        "type": chart_type,
        "unit": spec.unit,
        "x": x_col,
        "y": y_cols,
        "sorted_by": sort_by,
        "sort_dir": sort_dir,
        "top_n": raw_top_n,
        "sortable": [h for h in sheet.headers if h.lower() != "env"],
        "labels": labels,
        "series": series,
        "rows_total": rows_total,
        "rows_shown": len(kept),
        "warnings": warnings,
    }

    if chart_type == "table":
        cols = ([x_col] if x_col else []) + [c for c in y_cols if c != x_col]
        payload["rows"] = [{c: _format_cell(r.get(c)) for c in cols} for r in kept]

    return payload


_TABLE_LRU_MAX = 4
_table_lru_lock = threading.Lock()
_table_lru: OrderedDict[tuple[str, str, tuple[str, ...], str], pa.Table] = OrderedDict()


def _read_cached_table(
    parquet_path: Path,
    sheet_slug: str,
    columns: list[str],
    built_at: str,
) -> pa.Table:
    key = (str(parquet_path), sheet_slug, tuple(columns), built_at)
    with _table_lru_lock:
        hit = _table_lru.get(key)
        if hit is not None:
            _table_lru.move_to_end(key)
            return hit

    tbl = pq.read_table(parquet_path, columns=columns)
    with _table_lru_lock:
        _table_lru[key] = tbl
        _table_lru.move_to_end(key)
        while len(_table_lru) > _TABLE_LRU_MAX:
            _table_lru.popitem(last=False)
    return tbl


def _to_py_cell(val: Any) -> Cell:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=timezone.utc) if val.tzinfo is None else val.astimezone(timezone.utc)
    return val


def load_chart_rows(
    cache_dir: Path,
    sheet_meta: SheetMeta,
    *,
    columns: list[str],
    env: str | None,
    app_env: str,
    sort_by: str | None,
    sort_dir: str,
    limit: int,
    built_at: str = "",
) -> tuple[list[dict[str, Cell]], int]:
    """Read filtered, sorted top-N rows for a chart directly from the Parquet cache."""
    if not sheet_meta.parquet_file or sheet_meta.row_count == 0:
        return [], 0

    parquet_path = cache_dir / sheet_meta.parquet_file
    if not parquet_path.exists():
        return [], 0

    env_col = next((h for h in sheet_meta.headers if h.lower() == "env"), None)
    if env is not None and env_col is None and app_env.lower() != env.lower():
        return [], 0

    cols_to_read: list[str] = []
    for c in columns:
        if c in sheet_meta.headers and c not in cols_to_read:
            cols_to_read.append(c)
    if env is not None and env_col and env_col not in cols_to_read:
        cols_to_read.append(env_col)
    if sort_by and sort_by in sheet_meta.headers and sort_by not in cols_to_read:
        cols_to_read.append(sort_by)

    if not cols_to_read:
        return [], sheet_meta.row_count

    tbl = _read_cached_table(parquet_path, sheet_meta.slug, cols_to_read, built_at)

    if env is not None and env_col is not None:
        target = env.lower()
        raw_env = tbl[env_col].cast(pa.string())
        trimmed = pc.utf8_lower(pc.utf8_trim_whitespace(raw_env))
        is_blank = pc.or_kleene(pc.is_null(trimmed), pc.equal(trimmed, ""))
        if app_env.lower() == target:
            mask = pc.or_kleene(
                pc.or_kleene(pc.equal(trimmed, "all"), pc.equal(trimmed, target)),
                is_blank,
            )
        else:
            mask = pc.or_kleene(pc.equal(trimmed, "all"), pc.equal(trimmed, target))
        tbl = tbl.filter(mask)

    rows_total = tbl.num_rows
    if rows_total == 0:
        return [], 0

    if sort_by and sort_by in tbl.column_names:
        sort_col = tbl[sort_by]
        if pa.types.is_string(sort_col.type) or pa.types.is_large_string(sort_col.type):
            norm_str = pc.utf8_lower(pc.utf8_trim_whitespace(sort_col))
            empty_mask = pc.equal(norm_str, "")
            sort_key = pc.if_else(empty_mask, pa.scalar(None, type=pa.string()), norm_str)
            sort_tbl = pa.table({"__k": sort_key})
            indices = pc.sort_indices(
                sort_tbl,
                sort_keys=[("__k", "descending" if sort_dir == "desc" else "ascending")],
                null_placement="at_end",
            )
        else:
            indices = pc.sort_indices(
                tbl,
                sort_keys=[(sort_by, "descending" if sort_dir == "desc" else "ascending")],
                null_placement="at_end",
            )
        kept_tbl = tbl.take(indices[:limit])
    else:
        kept_tbl = tbl.slice(0, limit)

    col_dicts = kept_tbl.to_pydict()
    n_out = kept_tbl.num_rows
    rows_out: list[dict[str, Cell]] = []
    for idx in range(n_out):
        rows_out.append({c: _to_py_cell(col_dicts[c][idx]) for c in cols_to_read})
    return rows_out, rows_total


def build_chart_from_cache(
    spec: ChartSpec,
    sheet_meta: SheetMeta,
    cache_dir: Path,
    allowed_cols: list[str],
    choice: SortChoice,
    env: str | None,
    app_env: str,
    built_at: str = "",
) -> dict[str, Any]:
    """Build a chart payload by slicing only top-N sorted rows from Parquet."""
    allowed_set = set(allowed_cols)
    if allowed_cols:
        visible_headers = [h for h in sheet_meta.headers if h in allowed_set or h == "env"]
        if not visible_headers:
            visible_headers = list(sheet_meta.headers)
    else:
        visible_headers = list(sheet_meta.headers)

    visible_set = set(visible_headers)
    numeric = sheet_meta.numeric & visible_set
    dates = sheet_meta.dates & visible_set

    warnings: list[str] = []
    x_col = spec.x if (spec.x and spec.x in visible_headers) else (visible_headers[0] if visible_headers else None)
    chart_type = spec.type or ("line" if (x_col and x_col in dates) else "bar")

    y_cols = [c for c in spec.y if c in visible_headers] if spec.y else [
        h for h in visible_headers if h in numeric and h != x_col
    ]
    if chart_type == "pie" and len(y_cols) > 1:
        y_cols = y_cols[:1]

    sort_by: str | None = spec.sort_by if (spec.sort_by and spec.sort_by in visible_headers) else None
    if choice.by is not None:
        if choice.by in visible_headers:
            sort_by = choice.by
        elif choice.by != "":
            warnings.append(f"unknown sort column '{choice.by}'")

    sort_dir = choice.dir if choice.dir in ("asc", "desc") else spec.sort_dir
    if sort_dir not in ("asc", "desc"):
        sort_dir = "desc"

    raw_top_n = choice.top_n if choice.top_n is not None else spec.top_n
    limit = MAX_CHART_POINTS if raw_top_n is None else max(1, min(int(raw_top_n), MAX_CHART_POINTS))

    needed_cols = ([x_col] if x_col else []) + [c for c in y_cols if c != x_col]
    kept, rows_total = load_chart_rows(
        cache_dir,
        sheet_meta,
        columns=needed_cols,
        env=env,
        app_env=app_env,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        built_at=built_at,
    )

    if chart_type == "line" and x_col and x_col in dates:
        kept = _sort_rows(kept, x_col, "asc")

    series_rows = kept[:1] if chart_type == "stat" else kept
    labels = [_format_label(r.get(x_col)) if x_col else "" for r in kept]
    series = [
        {"name": col, "values": [_num_or_none(r.get(col)) for r in series_rows]}
        for col in y_cols
    ]

    payload: dict[str, Any] = {
        "chart": spec.chart,
        "title": spec.title,
        "type": chart_type,
        "unit": spec.unit,
        "x": x_col,
        "y": y_cols,
        "sorted_by": sort_by,
        "sort_dir": sort_dir,
        "top_n": raw_top_n,
        "sortable": [h for h in visible_headers if h.lower() != "env"],
        "labels": labels,
        "series": series,
        "rows_total": rows_total,
        "rows_shown": len(kept),
        "warnings": warnings,
    }

    if chart_type == "table":
        cols = ([x_col] if x_col else []) + [c for c in y_cols if c != x_col]
        payload["rows"] = [{c: _format_cell(r.get(c)) for c in cols} for r in kept]

    return payload
