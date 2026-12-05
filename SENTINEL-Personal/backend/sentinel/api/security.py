"""Security CVE & EOL API (GET /api/security)."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import request_scope
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.packs.facts import PackFactRow
from sentinel.security.eol import check_eol, load_eol_map
from sentinel.security.scan import CveFindingRow, trivy_db_age_days

router = APIRouter(prefix="/api/security", tags=["security"])


@router.get("")
@cached_view(60.0)
def get_security_overview(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    scope = request_scope(request)
    open_findings = [
        f for f in session.scalars(select(CveFindingRow).where(CveFindingRow.closed_at.is_(None))).all()
        if scope.has_host(f.host)
    ]
    hosts_scanned = len({f.host for f in open_findings})
    crit_count = sum(1 for f in open_findings if f.severity == "CRITICAL")
    high_count = sum(1 for f in open_findings if f.severity == "HIGH")

    by_app: dict[str, dict[str, int]] = {}
    by_host: dict[str, dict[str, int]] = {}
    for f in open_findings:
        a = by_app.setdefault(f.app, {"critical": 0, "high": 0, "total": 0})
        h = by_host.setdefault(f.host, {"critical": 0, "high": 0, "total": 0})
        a["total"] += 1
        h["total"] += 1
        if f.severity == "CRITICAL":
            a["critical"] += 1
            h["critical"] += 1
        elif f.severity == "HIGH":
            a["high"] += 1
            h["high"] += 1

    eol_map = load_eol_map()
    eol_hits: list[dict[str, Any]] = []
    for fact in session.scalars(select(PackFactRow).where(PackFactRow.kind == "version")).all():
        if not scope.has_home_app(fact.app):
            continue
        res = check_eol(fact.key, fact.value, eol_map, now)
        if res["eol"]:
            eol_hits.append({"app": fact.app, **res})

    db_dir = getattr(request.app.state.settings, "data_dir", Path("data")) / "trivy-db"
    db_age = trivy_db_age_days(Path(db_dir), now)
    db_stale = bool(db_age is not None and db_age > 14)

    top_findings = [
        {
            "host": f.host,
            "app": f.app,
            "package": f.package,
            "installed": f.installed,
            "fixed": f.fixed,
            "cve": f.cve,
            "severity": f.severity,
            "cvss": f.cvss,
        }
        for f in sorted(open_findings, key=lambda x: (0 if x.severity == "CRITICAL" else 1, -(x.cvss or 0.0)))
        if f.severity in ("CRITICAL", "HIGH")
    ][:100]

    return {
        "tiles": {
            "hosts_scanned": hosts_scanned,
            "critical": crit_count,
            "high": high_count,
            "eol_components": len(eol_hits),
        },
        "db_age_days": db_age,
        "db_stale_warning": f"vulnerability DB is {db_age} days old" if db_stale else None,
        "by_app": [{"app": k, **v} for k, v in sorted(by_app.items())],
        "by_host": [{"host": k, **v} for k, v in sorted(by_host.items())],
        "findings": top_findings,
        "eol": eol_hits,
    }
