"""Versions & drift (GET /api/versions).

- categories: product versions read from each app's API (pack facts, kind ``version``).
- hosts: the OS of each server from the probe (pack facts, kind ``host_os``).
- charts: counts per version for the donuts (OS, and each product category).
- drift: rule A (a server differs from the version most of its group runs) and rule B
  (differs from ``target_versions`` in the app YAML).
- eol: versions past or within 180 days of end of support (versions/eol.yaml).
- config_drift: collectors whose running config differs from the rendered one.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.envscope import fact_in_scope, request_scopes
from sentinel.fleet import AgentRow
from sentinel.inventory.loader import InventoryStore
from sentinel.packs.facts import PackFactRow
from sentinel.security.eol import load_eol_map
from sentinel.versions.host_os import host_groups

router = APIRouter(prefix="/api/versions", tags=["versions"])

EOL_WARN_DAYS = 180


def _detail(row: PackFactRow) -> dict:
    try:
        return json.loads(row.detail_json or "{}")
    except json.JSONDecodeError:
        return {}


def _eol(product: str, version: str, eol_map: dict, now: datetime) -> tuple[str, str | None]:
    """('past' | 'near' | 'ok', end-of-support date) for a product version."""
    prod = eol_map.get(product.lower(), {})
    date_s = prod.get(version) or prod.get(str(version).split(".", 1)[0])
    if not date_s:
        return "ok", None
    end = datetime.fromisoformat(str(date_s)).replace(tzinfo=timezone.utc)
    days = (end - now).days
    if days < 0:
        return "past", str(date_s)
    return ("near" if days <= EOL_WARN_DAYS else "ok"), str(date_s)


def _slices(values: list[str]) -> list[dict]:
    return [{"label": v, "value": n} for v, n in Counter(values).most_common()]


@router.get("")
@cached_view(60.0)
def get_versions(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    inv = store.current
    scope, everything = request_scopes(request)
    now = datetime.now(timezone.utc)
    eol_map = load_eol_map()

    facts = [
        r for r in session.scalars(select(PackFactRow).where(PackFactRow.kind.in_(("version", "host_os")))).all()
        if fact_in_scope(r.app, r.key, scope, everything)
    ]

    categories: dict[str, list[dict]] = {}
    drift: list[dict] = []
    eol: list[dict] = []

    for r in (f for f in facts if f.kind == "version"):
        detail = _detail(r)
        cat = detail.get("category", "app")
        app_file = inv.apps.get(r.app)
        product = str(detail.get("product") or (app_file.pack if app_file and app_file.pack else r.app))
        state, end = _eol(product, r.value, eol_map, now)
        categories.setdefault(cat, []).append({
            "app": r.app,
            "key": r.key,
            "version": r.value,
            "eol": state,
            "eol_date": end,
            "updated_at": r.updated_at.isoformat().replace("+00:00", "Z"),
        })
        if state != "ok":
            eol.append({"app": r.app, "key": r.key, "product": product, "version": r.value, "state": state, "date": end})
        for tv in (app_file.target_versions if app_file else []):
            if tv.category == cat and tv.version != r.value:
                drift.append({"app": r.app, "key": r.key, "category": cat, "actual": r.value,
                              "expected": tv.version, "reasons": ["target"]})

    # Servers: OS per host, drift inside its group, YAML targets and end of support.
    groups = host_groups(inv)
    os_rows = sorted((f for f in facts if f.kind == "host_os"), key=lambda x: x.key)
    by_group: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in os_rows:
        app, group, _role = groups.get(r.key, (r.app, "", ""))
        by_group[(app, group)].append(r.value)
    majority = {k: Counter(v).most_common(1)[0][0] for k, v in by_group.items() if k[1] and len(v) > 1}

    hosts: list[dict] = []
    for r in os_rows:
        detail = _detail(r)
        app, group, role = groups.get(r.key, (r.app, "", ""))
        reasons: list[str] = []
        expected = None
        peer = majority.get((app, group))
        if peer and peer != r.value:
            reasons.append("group")
            expected = peer
        app_file = inv.apps.get(app)
        for tv in (app_file.target_versions if app_file else []):
            if tv.category == "os" and (tv.role is None or tv.role == role) and tv.version != r.value:
                reasons.append("target")
                expected = tv.version
        state, end = _eol(str(detail.get("product", "")), str(detail.get("product_version", "")), eol_map, now)
        hosts.append({
            "host": r.key, "app": app, "group": group, "os": r.value,
            "version": detail.get("version") or None, "build": detail.get("build") or None,
            "eol": state, "eol_date": end, "drift": bool(reasons), "expected": expected,
            "updated_at": r.updated_at.isoformat().replace("+00:00", "Z"),
        })
        if reasons:
            drift.append({"app": app, "key": r.key, "category": "os", "actual": r.value,
                          "expected": expected, "reasons": reasons})
        if state != "ok":
            eol.append({"app": app, "key": r.key, "product": r.value, "version": r.value, "state": state, "date": end})

    charts = []
    if hosts:
        charts.append({"category": "os", "title": "Operating systems", "slices": _slices([h["os"] for h in hosts])})
    for cat, entries in sorted(categories.items()):
        charts.append({"category": cat, "title": f"{cat.capitalize()} versions",
                       "slices": _slices([f"{e['app']} {e['version']}" for e in entries])})

    config_drift = [
        {"app": a.app, "key": a.host, "detail": "The collector's running config differs from the one SENTINEL rendered"}
        for a in session.scalars(select(AgentRow).where(AgentRow.config_drift.is_(True))).all()
        if fact_in_scope(a.app, a.host, scope, everything)
    ]

    return {
        "categories": categories,
        "hosts": hosts,
        "charts": charts,
        "drift": drift,
        "eol": sorted(eol, key=lambda e: (e["state"] != "past", e["date"] or "")),
        "config_drift": config_drift,
    }
