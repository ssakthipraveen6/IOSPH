from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader

from sentinel.stores.metrics import StoreUnavailable

_TEMPLATES = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=True,
)


def is_schedule_due(schedule: dict[str, Any], now_utc: datetime) -> bool:
    """Return True if now_utc matches the schedule's day/hour/minute in its timezone.

    Weekly: ``day`` is the weekday, 0 = Monday ... 6 = Sunday.
    Monthly: ``day`` is the day of the month, 1-28 (a 0 from older saved schedules means the 1st).
    """
    tz = ZoneInfo(schedule.get("timezone", "UTC"))
    local = now_utc.astimezone(tz)
    day = int(schedule.get("day", 0))
    if schedule.get("kind", "weekly") == "monthly":
        day_ok = local.day == max(1, day)
    else:
        day_ok = local.weekday() == day
    return (
        day_ok
        and local.hour == int(schedule.get("hour", 9))
        and local.minute == int(schedule.get("minute", 0))
    )


def render_report(
    kind: Literal["weekly", "monthly"],
    period: str,
    data_sources: dict[str, Any],
    pdf_fn: Callable[[str], bytes] | None = None,
) -> bytes:
    """Render an SLA report to PDF, gracefully showing 'Data unavailable' if a store is down."""
    metrics = data_sources.get("metrics")
    apps = data_sources.get("apps", [])
    disabled_hours_map: dict[str, float] = data_sources.get("disabled_hours", {})
    metrics_unavailable = False

    window = "30d" if kind == "monthly" else "7d"
    rows = []
    for app_id in apps:
        availability = "no_data"
        if metrics is None:
            availability = "not_configured"
        elif not metrics_unavailable:
            # Share of 5-minute steps where no component of the app was critical (status 2; no data
            # is also written as 2). Maintenance (3) is planned, so it counts as available.
            # Disabled components (4) are left out; a step with every component disabled is skipped.
            query = (
                f'1 - avg_over_time((max((sentinel_component_status{{sentinel_app="{app_id}"}} != 4) == bool 2))[{window}:5m])'
            )
            try:
                samples = metrics.instant(query)
            except StoreUnavailable:
                metrics_unavailable = True
            else:
                if samples:
                    availability = f"{samples[0].value * 100:.2f}%"
        rows.append(
            {
                "app": app_id,
                "availability": "Data unavailable" if metrics_unavailable else availability,
                # No latency source is wired for reports yet, so say so instead of inventing a number.
                "p95_delta": "Data unavailable" if metrics_unavailable else "no_data",
                "disabled_hours": round(float(disabled_hours_map.get(app_id, 0.0)), 2),
            }
        )

    html = _TEMPLATES.get_template("sla.html.j2").render(
        kind=kind,
        period=period,
        rows=rows,
        metrics_unavailable=metrics_unavailable,
    )
    if pdf_fn is not None:
        return pdf_fn(html)
    return html.encode("utf-8")
