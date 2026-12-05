"""Filter, sort, and shape parsed Excel sheet data into chart payloads."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sentinel.exceldash.reader import Cell, ChartSpec, Sheet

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
