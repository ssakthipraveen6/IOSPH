"""Find the controllers that a CloudBees Operations Center manages, with their status.

SENTINEL reads the Operations Center item tree (``/api/json``) and keeps every item whose
class is a managed or connected controller, at any folder depth up to three. The names and
the online state come from the API, so nobody has to list controllers in the inventory.

A plain Jenkins (no Operations Center) has no such items: the caller then treats the
Jenkins URL itself as the one controller.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

_CONTROLLER_CLASS = re.compile(r"\.(Managed|Connected|Client)(Master|Controller)$")
_FIELDS = "name,fullName,url,_class,online,state,endpoint,approved"
# Folders can hold controllers, so walk three levels of jobs.
_TREE = f"jobs[{_FIELDS},jobs[{_FIELDS},jobs[{_FIELDS}]]]"
_ONLINE_STATES = {"STARTED", "RUNNING", "ONLINE", "CONNECTED", "OK"}


@dataclass
class Controller:
    name: str
    state: str  # online | offline | unknown
    endpoint: str | None  # the controller's own URL, when the API gives it
    oc_url: str | None  # the controller's page on the Operations Center


def _state(item: dict) -> str:
    online = item.get("online")
    if isinstance(online, bool):
        return "online" if online else "offline"
    raw = item.get("state")
    if isinstance(raw, str) and raw:
        return "online" if raw.upper() in _ONLINE_STATES else "offline"
    return "unknown"


def _walk(items: list, out: list[Controller]) -> None:
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if _CONTROLLER_CLASS.search(str(item.get("_class", ""))):
            endpoint = item.get("endpoint")
            out.append(
                Controller(
                    name=str(item.get("fullName") or item.get("name") or "unknown"),
                    state=_state(item),
                    endpoint=str(endpoint).rstrip("/") if isinstance(endpoint, str) and endpoint.startswith("http") else None,
                    oc_url=item.get("url"),
                )
            )
        elif item.get("jobs"):
            _walk(item["jobs"], out)


def discover_controllers(
    base: str,
    http: httpx.Client,
    headers: dict[str, str],
    auth: tuple[str, str] | None,
    timeout: float = 15.0,
) -> list[Controller]:
    """Controllers under the Operations Center at ``base``; [] for a plain Jenkins."""
    resp = http.get(f"{base}/api/json?tree={quote(_TREE, safe='[],')}", headers=headers, auth=auth, timeout=timeout)
    resp.raise_for_status()
    out: list[Controller] = []
    _walk(resp.json().get("jobs", []), out)
    out.sort(key=lambda c: c.name.lower())
    return out
