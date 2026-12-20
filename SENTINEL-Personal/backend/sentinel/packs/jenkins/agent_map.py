"""Join Jenkins controller API agent lists with host `agent.bat` / `agent.sh` configs."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


def _norm_host(name: str) -> str:
    return (name or "").strip().lower().split(".", 1)[0]


@dataclass
class AgentAssignment:
    host: str
    controller: str | None
    oc: str | None
    source: str  # api | agent_file | unassigned | mismatch
    state: str   # online | offline | configured_not_connected | unassigned | mismatch


def join_agent_map(
    hosts: Iterable[str],
    api_agents: Iterable[dict[str, str]],
    file_configs: Iterable[dict[str, str]],
    controller_url_to_info: dict[str, tuple[str, str]] | None = None,
) -> list[AgentAssignment]:
    """Resolve each host's controller/OC assignment across API and script sources.

    - ``api_agents``: dicts with ``agent``, ``controller``, ``oc``, optional ``state``.
    - ``file_configs``: dicts with ``host``, ``controller_url``, optional ``agent``.
    - ``controller_url_to_info``: mapping normalized controller URL -> ``(controller_name, oc)``.
    """
    url_map = {k.rstrip("/").lower(): v for k, v in (controller_url_to_info or {}).items()}

    api_by_host: dict[str, list[dict[str, str]]] = {}
    for row in api_agents:
        key = _norm_host(str(row.get("agent") or row.get("host") or ""))
        if key:
            api_by_host.setdefault(key, []).append(row)

    file_by_host: dict[str, dict[str, str]] = {}
    for row in file_configs:
        key = _norm_host(str(row.get("host") or row.get("agent") or ""))
        if key:
            file_by_host[key] = row

    out: list[AgentAssignment] = []
    for h in hosts:
        key = _norm_host(h)
        api_hits = api_by_host.get(key, [])
        fc = file_by_host.get(key)
        file_info = None
        if fc and fc.get("controller_url"):
            file_info = url_map.get(str(fc["controller_url"]).rstrip("/").lower())

        distinct_api_ctls = {(r.get("controller", ""), r.get("oc", "")) for r in api_hits}
        if len(distinct_api_ctls) > 1:
            first = api_hits[0]
            out.append(AgentAssignment(h, first.get("controller"), first.get("oc"), "mismatch", "mismatch"))
            continue

        if len(api_hits) == 1:
            a = api_hits[0]
            api_ctl = a.get("controller")
            api_oc = a.get("oc")
            if file_info and file_info[0] != api_ctl:
                out.append(AgentAssignment(h, api_ctl, api_oc, "mismatch", "mismatch"))
            else:
                out.append(AgentAssignment(h, api_ctl, api_oc, "api", a.get("state") or "online"))
            continue

        if file_info:
            out.append(AgentAssignment(h, file_info[0], file_info[1], "agent_file", "configured_not_connected"))
            continue

        out.append(AgentAssignment(h, None, None, "unassigned", "unassigned"))
    return out
