"""Switching a view off on the Features page also closes the APIs behind it.

Before this, a view that was off only disappeared from the menu: anyone who
knew the URL could still call its API. An API that several views share stays
open while any of those views is on. APIs that the whole UI needs (login,
settings, the Features page itself, audit, ingest, fix actions, AI explain,
and the shared change and log panels) are never closed here.
"""
from fastapi import HTTPException, Request

from sentinel.switches import switches_for_request

# API prefix -> the views that use it (from the frontend's calls).
API_VIEWS: dict[str, tuple[str, ...]] = {
    "/api/problems": ("problems", "correlation"),
    "/api/correlation": ("correlation",),
    "/api/risks": ("correlation", "home", "estate"),
    "/api/services": ("tracing", "apps"),
    "/api/traces": ("tracing", "apps"),
    "/api/history": ("problems",),
    "/api/issues": ("problems", "apps"),
    "/api/dynatrace": ("alerts", "correlation"),
    "/api/alerts": ("alert-rules",),
    "/api/ask": ("ask", "home"),
    "/api/apps": ("apps", "health-checks"),
    "/api/hosts": ("hosts",),
    "/api/databases": ("databases",),
    "/api/kubernetes": ("kubernetes",),
    "/api/avi-nas": ("avi-nas", "network-edge", "storage"),
    "/api/metrics": ("metrics", "kubernetes"),
    "/api/dashboards": ("metrics",),
    "/api/excel-dashboards": ("reports", "apps"),
    "/api/journeys": ("apps", "health-checks"),
    "/api/checks": ("health-checks",),
    "/api/versions": ("versions",),
    "/api/licences": ("licences",),
    "/api/capacity": ("capacity",),
    "/api/management": ("management",),
    "/api/leadership": ("leadership",),
    "/api/shared-infra": ("leadership",),
    "/api/slos": ("management",),
    "/api/reports": ("reports",),
    "/api/status": ("status",),
    "/api/maintenance": ("maintenance", "changes"),
    "/api/fleet": ("collectors",),
    "/api/estate/graph": ("estate", "home"),
    "/api/estate": ("home", "estate"),
    "/api/topology": ("home", "estate"),
}

_PREFIXES = sorted(API_VIEWS, key=len, reverse=True)


def views_for_path(path: str) -> tuple[str, ...]:
    for prefix in _PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return API_VIEWS[prefix]
    return ()


def view_gate(request: Request) -> None:
    """App-wide dependency: 403 when every view that uses this API is switched off."""
    views = views_for_path(request.url.path)
    if not views:
        return
    sw = switches_for_request(request)
    if not any(sw.is_on("view", v) for v in views):
        raise HTTPException(
            status_code=403,
            detail=f"The {', '.join(views)} view is switched off on the Features page",
        )
