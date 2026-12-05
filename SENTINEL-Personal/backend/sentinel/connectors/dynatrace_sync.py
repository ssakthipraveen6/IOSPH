"""Keeps the open Dynatrace problems (optional feed) in the settings table for the Alerts view.

A problem belongs to the apps whose YAML lists one of its management zones
(``dynatrace: {management_zones: [...]}``); problems of no listed zone are kept with no app.
When a read fails the last good list stays, with the error.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from sentinel.config import Settings
from sentinel.connectors.dynatrace import DynatraceConnector, ExternalProblem
from sentinel.inventory.loader import Inventory
from sentinel.settings_store import SettingRow

SECTION = "dynatrace_problems"


def apps_for(problem: ExternalProblem, inv: Inventory) -> list[str]:
    zones = {z.casefold() for z in problem.zones}
    return sorted(
        app_id for app_id, app in inv.apps.items()
        if app.enabled and zones & {z.casefold() for z in app.dynatrace.management_zones}
    )


def load(session: Session) -> dict[str, Any]:
    row = session.get(SettingRow, SECTION)
    return dict(row.data or {}) if row is not None else {}


def _save(session: Session, data: dict[str, Any]) -> None:
    row = session.get(SettingRow, SECTION)
    if row is None:
        session.add(SettingRow(section=SECTION, data=data))
    else:
        row.data = data
    session.commit()


def sync_dynatrace(
    session: Session,
    inv: Inventory,
    settings: Settings,
    now: datetime,
    get_secret: Callable[[str], str],
    http: httpx.Client,
    connector: DynatraceConnector | None = None,
) -> dict[str, Any]:
    """Read the open problems once; returns the stored status (ok, error, count)."""
    conn = connector or DynatraceConnector(
        settings.dynatrace_url, settings.dynatrace_token_secret, enabled=bool(settings.dynatrace_url),
        http=http, get_secret=get_secret, problem_selector=settings.dynatrace_problem_selector,
    )
    data = load(session)
    at = now.isoformat().replace("+00:00", "Z")
    try:
        problems = conn.open_problems()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        reason = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else str(exc)[:200]
        data["sync"] = {"at": at, "ok": False, "error": f"Dynatrace not read: {reason}", "count": len(data.get("items") or [])}
        _save(session, data)
        return data["sync"]
    items = [{**asdict(p), "apps": apps_for(p, inv)} for p in problems]
    # Demo problems (stg_demo) are kept; they never come from a real tenant.
    demo = [i for i in data.get("items") or [] if str(i.get("id", "")).startswith("demo-")]
    data = {"items": demo + items, "sync": {"at": at, "ok": True, "error": None, "count": len(items)}}
    _save(session, data)
    return data["sync"]
