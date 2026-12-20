from collections.abc import Callable
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.fleet import AgentRow
from sentinel.inventory.models import AppFile
from sentinel.packs.base import resolve_url_and_auth
from sentinel.packs.jenkins.controllers import discover_controllers
from sentinel.stores.metrics import MetricsClient, StoreUnavailable


def fetch_jenkins_ops(
    app: AppFile,
    http: httpx.Client,
    get_secret: Callable[[str], str],
    metrics: MetricsClient | None = None,
    session: Session | None = None,
    max_calls_per_controller: int = 200,
) -> dict[str, Any]:
    default_base, headers, auth = resolve_url_and_auth(app, get_secret)
    controllers_out: list[dict[str, Any]] = []
    queue_items: list[dict[str, Any]] = []
    offline_agents: list[dict[str, Any]] = []

    # Which controllers to show: found from the Operations Center API first; otherwise node groups
    # with role controller that give a URL; otherwise the Jenkins URL itself as the one controller.
    targets: list[tuple[str, str, str | None, str]] = []  # (id, name, base url or None, state)
    if default_base:
        try:
            for c in discover_controllers(default_base, http, headers, auth):
                targets.append((c.name, c.name, c.endpoint, c.state))
        except (httpx.HTTPError, ValueError):
            pass
    if not targets:
        for g in app.node_groups:
            if g.role == "controller" and g.hosts and g.hosts[0].startswith("http"):
                targets.append((g.id, g.name, g.hosts[0].rstrip("/"), "unknown"))
    if not targets and default_base:
        targets.append(("jenkins", app.name, default_base.rstrip("/"), "unknown"))

    for ctl_id, ctl_name, base, ctl_state in targets:
        if not base:
            # The Operations Center knows the controller but not its own URL: show its status only.
            controllers_out.append({"id": ctl_id, "name": ctl_name, "state": ctl_state, "executors_busy": None,
                                    "executors_total": None, "queue_length": None, "heap_pct": "not_configured",
                                    "version": None, "plugin_count": None})
            continue
        calls = 0

        def _get(path: str):
            nonlocal calls
            if calls >= max_calls_per_controller:
                return None
            calls += 1
            return http.get(f"{base}{path}", headers=headers, auth=auth, timeout=10.0)

        ver = None
        plugin_count = None
        exec_busy = 0
        exec_total = 0
        heap_pct: float | str = "not_configured"
        q_len = 0

        try:
            r_api = _get("/api/json?tree=mode")
            if r_api is not None and r_api.status_code == 200:
                ver = r_api.headers.get("X-Jenkins")

            r_comp = _get("/computer/api/json?tree=busyExecutors,totalExecutors,computer[displayName,offline,offlineCauseReason,assignedLabels[name]]")
            if r_comp is not None and r_comp.status_code == 200:
                cd = r_comp.json()
                exec_busy = int(cd.get("busyExecutors", 0))
                exec_total = int(cd.get("totalExecutors", 0))
                for c in cd.get("computer", []):
                    if c.get("offline"):
                        offline_agents.append(
                            {
                                "controller": ctl_id,
                                "name": c.get("displayName"),
                                "reason": c.get("offlineCauseReason") or "offline",
                            }
                        )

            r_q = _get("/queue/api/json?tree=items[task[name],inQueueSince,why]")
            if r_q is not None and r_q.status_code == 200:
                items = r_q.json().get("items", [])
                q_len = len(items)
                for it in items:
                    queue_items.append(
                        {
                            "controller": ctl_id,
                            "job": (it.get("task") or {}).get("name", "unknown"),
                            "waiting_since": it.get("inQueueSince"),
                            "why": it.get("why") or "",
                        }
                    )

            r_plug = _get("/pluginManager/api/json?depth=0")
            if r_plug is not None and r_plug.status_code == 200:
                plugin_count = len(r_plug.json().get("plugins", []))

            r_met = _get("/metrics/currentUser/metrics")
            if r_met is not None and r_met.status_code == 200:
                gauges = r_met.json().get("gauges", {})
                used = (gauges.get("vm.memory.heap.used") or {}).get("value")
                max_v = (gauges.get("vm.memory.heap.max") or {}).get("value")
                if used is not None and max_v:
                    heap_pct = round((float(used) / float(max_v)) * 100.0, 1)
        except Exception:
            pass

        if ctl_state == "unknown":
            ctl_state = "online" if ver is not None or exec_total else "offline"
        controllers_out.append(
            {
                "id": ctl_id,
                "name": ctl_name,
                "state": ctl_state,
                "executors_busy": exec_busy,
                "executors_total": exec_total,
                "queue_length": q_len,
                "heap_pct": heap_pct,
                "version": ver,
                "plugin_count": plugin_count,
            }
        )

    queue_items.sort(key=lambda x: x.get("waiting_since") or 0)

    build_clusters: list[dict[str, Any]] = []
    if metrics is not None:
        try:
            for s in metrics.instant('kube_pod_status_phase{phase="Pending"}'):
                build_clusters.append({"cluster": s.labels.get("cluster", ""), "pending_pods": int(s.value)})
        except StoreUnavailable:
            pass

    jump_servers: list[dict[str, Any]] = []
    if session is not None:
        for r in session.scalars(select(AgentRow).where(AgentRow.app == app.app)).all():
            if "jump" in r.host:
                jump_servers.append({"host": r.host, "state": r.state, "agent_version": r.agent_version})

    return {
        "agent_map": agent_map(metrics, app.app),
        "controllers": controllers_out,
        "build_clusters": build_clusters,
        "offline_agents": offline_agents,
        "jump_servers": jump_servers,
        "queue": queue_items[:20],
    }


_AGENT_ORDER = {"mismatch": 0, "unassigned": 1, "configured_not_connected": 2, "offline": 3}


def agent_map(metrics: MetricsClient | None, app_id: str, limit: int = 500) -> dict[str, Any]:
    """Agent host -> controller/OC from the node-group job (series jenkins_agent_assignment).

    Problems first (one host on two controllers, no controller at all, configured in agent.bat
    but not connected, offline). ``by_controller`` counts every host per controller and state."""
    if metrics is None:
        return {"rows": [], "by_controller": [], "total": 0, "state": "no_data"}
    try:
        samples = [s for s in metrics.instant("jenkins_agent_assignment") if s.labels.get("sentinel_app") == app_id]
    except StoreUnavailable:
        return {"rows": [], "by_controller": [], "total": 0, "state": "unavailable"}
    rows = [{k: s.labels.get(k, "") for k in ("agent_host", "group", "controller", "oc", "tier", "source", "state")}
            for s in samples]
    rows.sort(key=lambda r: (_AGENT_ORDER.get(r["state"], 9), r["controller"], r["agent_host"]))
    counts: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r["controller"] or "unassigned", r["oc"])
        c = counts.setdefault(key, {"controller": key[0], "oc": key[1], "tier": r["tier"], "hosts": 0, "problems": 0})
        c["hosts"] += 1
        if r["state"] in _AGENT_ORDER:
            c["problems"] += 1
    by_ctl = sorted(counts.values(), key=lambda c: (-c["problems"], c["controller"]))
    return {"rows": rows[:limit], "by_controller": by_ctl, "total": len(rows),
            "state": "ok" if rows else "no_data"}
