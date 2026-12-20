"""Jenkins build agents across every Operations Center and every controller, and the agent map.

Agents are spread across the controllers of all OCs (an OC's own /computer list only shows the
agents attached to the OC itself), so each online controller's /computer list is read too, in a
thread pool of ``SENTINEL_JENKINS_POLL_WORKERS``. The result is joined with the probe's
``agent.bat`` / agent script check (``sentinel_probe_jenkins_agent_file_ok``, controller URL
only, the -secret is never read) so a host whose agent is configured but not connected still
shows which controller it belongs to.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

import httpx

from sentinel.packs.jenkins.agent_map import join_agent_map
from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)

_COMPUTERS = "/computer/api/json?tree=computer[displayName,offline,idle,temporarilyOffline,assignedLabels[name]]"
_CACHE_S = 120.0
_cache: dict[str, tuple[float, "AgentScan"]] = {}
_lock = threading.Lock()
# Set once at worker/API start (configure()); the pack's poll() has no settings argument.
_tuning: dict[str, Any] = {"workers": 8, "max_controllers": 50, "tier_patterns": {"aps": "aps", "dev": "dev"}}


def configure(settings: Any) -> None:
    """Apply SENTINEL_JENKINS_POLL_WORKERS / _MAX_CONTROLLERS_PER_POLL / _TIER_PATTERNS."""
    _tuning["workers"] = max(1, int(getattr(settings, "jenkins_poll_workers", 8) or 8))
    _tuning["max_controllers"] = max(1, int(getattr(settings, "jenkins_max_controllers_per_poll", 50) or 50))
    _tuning["tier_patterns"] = dict(getattr(settings, "jenkins_tier_patterns", None) or {"aps": "aps", "dev": "dev"})


def tuning() -> dict[str, Any]:
    return _tuning


def tier_of(name: str, patterns: dict[str, str] | None = None) -> str:
    """Tier from a controller name: SENTINEL_JENKINS_TIER_PATTERNS maps a word to a tier."""
    low = (name or "").lower()
    for word, tier in (patterns or _tuning["tier_patterns"]).items():
        if re.search(rf"(^|[^a-z0-9]){re.escape(word.lower())}([^a-z0-9]|$)", low):
            return tier
    return "other"


@dataclass
class AgentScan:
    agents: list[dict[str, str]] = field(default_factory=list)        # agent, controller, oc, tier, state, labels
    controller_urls: dict[str, tuple[str, str]] = field(default_factory=dict)  # url -> (controller, oc)
    errors: list[str] = field(default_factory=list)                    # controllers that could not be read
    configured: bool = True                                            # False: no Jenkins URL to read


def _state(comp: dict) -> str:
    if comp.get("offline") or comp.get("temporarilyOffline"):
        return "offline"
    return "idle" if comp.get("idle") else "busy"


def _read(http: httpx.Client, base: str, headers: dict, auth: Any, controller: str, oc: str, tier: str) -> list[dict[str, str]]:
    resp = http.get(f"{base}{_COMPUTERS}", headers=headers, auth=auth, timeout=15.0)
    resp.raise_for_status()
    out: list[dict[str, str]] = []
    for comp in resp.json().get("computer", []):
        labels = [lbl.get("name", "") for lbl in comp.get("assignedLabels", []) if isinstance(lbl, dict)]
        name = str(comp.get("displayName") or "")
        if not name or "Built-In" in name or any(x in ("master", "built-in") for x in labels):
            continue  # the controller's own built-in node is not a build agent
        out.append({"agent": name, "controller": controller, "oc": oc, "tier": tier,
                    "state": _state(comp), "labels": ",".join(labels)})
    return out


def scan_agents(app: Any, http: httpx.Client, get_secret: Callable[[str], str], settings: Any = None,
                use_cache: bool = True) -> AgentScan:
    """Every agent of every OC and controller of this Jenkins app (cached two minutes)."""
    from sentinel.packs.base import resolve_targets
    from sentinel.packs.jenkins.controllers import discover_controllers

    key = app.app
    if use_cache:
        with _lock:
            hit = _cache.get(key)
            if hit and time.monotonic() - hit[0] < _CACHE_S:
                return hit[1]
    if settings is not None:
        configure(settings)
    workers, max_ctl, patterns = _tuning["workers"], _tuning["max_controllers"], _tuning["tier_patterns"]

    targets = resolve_targets(app, get_secret, role="operations_center")
    if not targets:
        # A plain Jenkins (no OC role set): the "url" component, else the first URL of the app's
        # own environment (never a staging URL in a prod install's agent count).
        every = resolve_targets(app, get_secret)
        targets = [t for t in every if t.id == "url"] or \
            [t for t in every if not t.env or t.env == getattr(app, "env", None)][:1]
    scan = AgentScan()
    scan.configured = bool(targets)
    jobs: list[tuple[str, dict, Any, str, str, str]] = []  # (url, headers, auth, controller, oc, tier)
    for t in targets:
        oc = t.labels.get("oc") or t.instance or t.id
        scan.controller_urls[t.url.rstrip("/").lower()] = (oc, oc)
        jobs.append((t.url, t.headers, t.auth, oc, oc, tier_of(oc, patterns)))
        try:
            found = discover_controllers(t.url, http, t.headers, t.auth)
        except (httpx.HTTPError, ValueError) as exc:
            scan.errors.append(f"{oc}: controller list ({type(exc).__name__})")
            found = []
        for c in found:
            if c.endpoint:
                scan.controller_urls[c.endpoint.rstrip("/").lower()] = (c.name, oc)
        online = [c for c in found if c.state == "online" and c.endpoint][:max_ctl]
        for c in online:
            jobs.append((c.endpoint, t.headers, t.auth, c.name, oc, tier_of(c.name, patterns)))

    def _one(job):
        url, headers, auth, ctl, oc, tier = job
        try:
            return _read(http, url, headers, auth, ctl, oc, tier), None
        except (httpx.HTTPError, ValueError) as exc:
            return [], f"{ctl}: agents ({type(exc).__name__})"

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(jobs)))) as pool:
        for rows, err in pool.map(_one, jobs):
            scan.agents.extend(rows)
            if err:
                scan.errors.append(err)
    if use_cache:
        with _lock:
            _cache[key] = (time.monotonic(), scan)
    return scan


def refresh_scan(app: Any, http: httpx.Client, get_secret: Callable[[str], str], settings: Any) -> AgentScan:
    """Fresh read with this install's pool size and tier words, stored for group_members to reuse."""
    scan = scan_agents(app, http, get_secret, settings, use_cache=False)
    with _lock:
        _cache[app.app] = (time.monotonic(), scan)
    return scan


def agent_map_samples(app_id: str, group_id: str, hosts: list[str], scan: AgentScan,
                      file_rows: list[dict[str, str]], now: datetime) -> list[Sample]:
    """One ``jenkins_agent_assignment`` series per host (value 1) and per-controller counts."""
    assignments = join_agent_map(hosts, scan.agents, file_rows, scan.controller_urls)
    tiers = {(a["controller"], a["oc"]): a["tier"] for a in scan.agents}
    out: list[Sample] = []
    per_ctl: dict[tuple[str, str, str], int] = {}
    for a in assignments:
        ctl, oc = a.controller or "", a.oc or ""
        tier = tiers.get((ctl, oc), "")
        out.append(Sample({"sentinel_app": app_id, "group": group_id, "agent_host": a.host, "controller": ctl,
                           "oc": oc, "tier": tier, "source": a.source, "state": a.state}, 1.0, now,
                          "jenkins_agent_assignment"))
        per_ctl[(ctl or "unassigned", oc, a.state)] = per_ctl.get((ctl or "unassigned", oc, a.state), 0) + 1
    for (ctl, oc, state), n in sorted(per_ctl.items()):
        out.append(Sample({"sentinel_app": app_id, "group": group_id, "controller": ctl, "oc": oc, "state": state},
                          float(n), now, "jenkins_agents_by_controller"))
    return out


def file_rows_from_metrics(metrics: Any, app_id: str) -> list[dict[str, str]]:
    """Probe agent-script results: host, controller URL, agent name (the -secret is never read)."""
    if metrics is None:
        return []
    try:
        samples = metrics.instant("sentinel_probe_jenkins_agent_file_ok")
    except Exception as exc:  # store down: the API view still works, files just aren't joined
        logger.warning("agent map: probe agent-file results not read (%s)", type(exc).__name__)
        return []
    rows = []
    for s in samples:
        lb = s.labels
        if s.value < 1 or not lb.get("controller_url"):
            continue
        app = lb.get("sentinel_app")
        if app and app != app_id:
            continue
        rows.append({"host": lb.get("host_name") or lb.get("host") or "", "controller_url": lb["controller_url"],
                     "agent": lb.get("agent") or ""})
    return rows
