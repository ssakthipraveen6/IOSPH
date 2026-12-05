"""Runs each app's golden journeys (app YAML ``journeys:``) when due and keeps the last run.

The last run of every journey is stored in the settings table (section ``journey_runs``), so
both SENTINEL VMs show the same result and the failed step's screenshot, whichever node ran it.
"""
from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import datetime
import logging
from typing import Any

import httpx
from sqlalchemy.orm import Session

from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import Journey
from sentinel.journeys.runner import JourneyRun, run_journey
from sentinel.settings_store import SettingRow
from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)

SECTION = "journey_runs"
# A failed browser step's screenshot is kept with the run; bigger ones are dropped.
MAX_SHOT_BYTES = 1_500_000


def journey_key(app: str, name: str) -> str:
    return f"{app}/{name}"


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _load(session: Session) -> dict[str, Any]:
    row = session.get(SettingRow, SECTION)
    return dict(row.data or {}) if row is not None else {}


def last_runs(session: Session, app: str | None = None) -> list[dict[str, Any]]:
    """Last run of each journey (of one app when given), newest first."""
    runs = [r for r in _load(session).values() if isinstance(r, dict) and (app is None or r.get("app") == app)]
    return sorted(runs, key=lambda r: r.get("at") or "", reverse=True)


def screenshot(session: Session, run_id: str, step_id: str) -> bytes | None:
    for rec in _load(session).values():
        failed = (rec or {}).get("failed_step") or {}
        if rec.get("run_id") == run_id and failed.get("id") == step_id and rec.get("screenshot"):
            return base64.b64decode(rec["screenshot"])
    return None


def due(inv: Inventory, runs: dict[str, Any], now: datetime, is_on: Callable[[str, str], bool]) -> list[tuple[str, Journey]]:
    """Journeys that are switched on and whose last run is older than their interval."""
    out: list[tuple[str, Journey]] = []
    for app_id, app in sorted(inv.apps.items()):
        if not app.enabled or not is_on("app", app_id):
            continue
        for j in app.journeys:
            if not j.enabled:
                continue
            if j.component and not is_on("component", f"{app_id}/{j.component}"):
                continue
            last = (runs.get(journey_key(app_id, j.name)) or {}).get("at")
            if last:
                try:
                    age = (now - datetime.fromisoformat(str(last).replace("Z", "+00:00"))).total_seconds()
                except ValueError:
                    age = None
                if age is not None and age < j.every_s - 5:
                    continue
            out.append((app_id, j))
    return out


def _clean_attrs(attrs: Any) -> dict[str, Any]:
    if not isinstance(attrs, dict):
        return {}
    return {str(k): v for k, v in attrs.items() if isinstance(v, (str, int, float, bool)) or v is None}


def record(app_id: str, journey: Journey, res: JourneyRun, at: datetime) -> dict[str, Any]:
    steps = [
        {
            "id": f"step-{i}",
            "name": s.get("name"),
            "ms": s.get("ms"),
            "ok": bool(s.get("ok")),
            "state": s.get("state"),
            "error": s.get("error"),
            "attrs": _clean_attrs(s.get("attrs")),
        }
        for i, s in enumerate(res.steps)
    ]
    failed = steps[res.failed_step] if res.failed_step is not None and res.failed_step < len(steps) else None
    shot = res.screenshot_png if res.screenshot_png and len(res.screenshot_png) <= MAX_SHOT_BYTES else None
    return {
        "app": app_id,
        "journey": journey.name,
        "component": journey.component,
        "ok": res.ok,
        "at": _iso(at),
        "run_id": res.run_id,
        "duration_ms": round(sum(float(s.get("ms") or 0.0) for s in res.steps), 2),
        "steps": steps,
        "failed_step": {"id": failed["id"], "name": failed["name"], "error": failed["error"]} if failed else None,
        "screenshot": base64.b64encode(shot).decode("ascii") if shot else None,
    }


def run_due(
    session: Session,
    inv: Inventory,
    now: datetime,
    is_on: Callable[[str, str], bool],
    http: httpx.Client,
    get_secret: Callable[[str], str] | None = None,
    runner: Callable[..., JourneyRun] = run_journey,
) -> list[Sample]:
    """Run every due journey, store its last run and return the journey_up / duration samples."""
    runs = _load(session)
    samples: list[Sample] = []
    for app_id, j in due(inv, runs, now, is_on):
        spec = {"name": j.name, "steps": [s.model_dump(exclude_none=True) for s in j.steps]}
        try:
            res = runner(spec, http=http, timeout_s=j.timeout_s, get_secret=get_secret)
        except Exception as exc:  # a broken step must not stop the other journeys
            logger.warning("Journey %s/%s could not run: %s", app_id, j.name, exc)
            res = JourneyRun(ok=False, steps=[{"name": "start", "ms": 0.0, "ok": False, "state": "failed", "error": str(exc)[:300]}],
                             failed_step=0)
        rec = record(app_id, j, res, now)
        runs[journey_key(app_id, j.name)] = rec
        labels = {"sentinel_app": app_id, "journey": j.name}
        if j.component:
            labels["sentinel_component"] = f"{app_id}/{j.component}"
        reason = None if res.ok else f"{(rec['failed_step'] or {}).get('name') or 'step'}: {(rec['failed_step'] or {}).get('error') or 'failed'}"[:200]
        samples.append(Sample(labels=dict(labels), value=1.0 if res.ok else 0.0, at=now, name="journey_up", reason=reason))
        samples.append(Sample(labels=dict(labels), value=rec["duration_ms"], at=now, name="journey_duration_ms"))

    # Journeys removed from the YAML drop out of the stored list.
    wanted = {journey_key(a, j.name) for a, app in inv.apps.items() for j in app.journeys}
    runs = {k: v for k, v in runs.items() if k in wanted or str(k).startswith("demo-")}
    row = session.get(SettingRow, SECTION)
    if row is None:
        session.add(SettingRow(section=SECTION, data=runs))
    else:
        row.data = runs
    session.commit()
    return samples
