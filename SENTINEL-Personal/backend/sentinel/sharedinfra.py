"""Shared infra that other teams own: which incidents on it hit our DevOps tools.

An incident counts when a shared item (``inventory/shared.yaml``) caused an issue to at
least one of our apps. Three sources, each incident counted once:

1. ``sentinel``  - a SENTINEL problem whose root is ``shared/<id>`` (or, after an operator
                   rejected the root, whose ``actual_root`` is) and that affected an app.
2. ``owner_inc`` - a ServiceNow incident on the shared item's ``snow_ci`` that overlaps an
                   issue on an app that uses the item: an alert on the app or one of its
                   components, or an incident on the app's CIs, within ``MATCH_WINDOW``.
3. ``linked``    - a ServiceNow incident on one of our CIs linked (parent/child) to an
                   incident on the shared item's CI.

A SENTINEL problem and a ServiceNow incident on the same shared item that start within
``MATCH_WINDOW`` of each other are the same incident: they are merged and ``found_by``
lists every source that saw it. Pure functions only; the API in api/shared_infra.py reads
the rows and calls ``attribute``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sentinel.itsm.models import priority_label

MATCH_WINDOW = timedelta(minutes=60)
RESOLVED_STATES = {"6", "7", "8", "resolved", "closed", "canceled", "cancelled"}

# How SENTINEL can watch each kind of shared item, from the outside or with read-only access.
# L0 = outside-in only (no access from the owner team), L1 = read-only API or user.
WATCH_BY_KIND: dict[str, tuple[str, str]] = {
    "ldap": ("L0", "LDAP bind and base search with our service account"),
    "sso": ("L0", "Sign-in metadata fetch, certificate expiry and token request"),
    "avi_controller": ("L1", "Read-only Avi API user: virtual services, pool members, SSL expiry"),
    "nas_filer": ("L1", "Read-only NAS REST or SNMP: share use and latency, mount checks from our hosts"),
    "db_cluster": ("L1", "Read-only monitoring DB user: connections, locks, replication lag, disk"),
    "k8s_cluster": ("L1", "Read-only kube role on our namespaces: pods, volumes, node pressure"),
}


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@dataclass
class SharedIncident:
    shared_id: str
    started_at: datetime
    ended_at: datetime | None
    tools: set[str] = field(default_factory=set)
    found_by: list[str] = field(default_factory=list)
    priority: str = ""
    our_inc: str = ""
    owner_inc: str = ""
    owner_inc_sys_id: str = ""
    problem_id: str = ""
    what: str = ""
    status: str = "open"

    def minutes(self, now: datetime) -> int:
        end = self.ended_at or now
        return max(0, int(round((end - self.started_at).total_seconds() / 60.0)))

    def add_source(self, src: str) -> None:
        if src not in self.found_by:
            self.found_by.append(src)

    def as_dict(self, now: datetime, names: dict[str, str]) -> dict[str, Any]:
        return {
            "shared_id": self.shared_id,
            "shared_name": names.get(self.shared_id, self.shared_id),
            "started_at": self.started_at.isoformat().replace("+00:00", "Z"),
            "ended_at": self.ended_at.isoformat().replace("+00:00", "Z") if self.ended_at else None,
            "minutes": self.minutes(now),
            "priority": self.priority or None,
            "our_inc": self.our_inc or None,
            "owner_inc": self.owner_inc or None,
            "problem_id": self.problem_id or None,
            "tools": sorted(self.tools),
            "what": self.what,
            "status": self.status,
            "found_by": list(self.found_by),
        }


def problem_apps(p: Any) -> set[str]:
    """App ids a problem affected. The engine stores dependency-map node ids ("app:jenkins");
    older rows hold the bare id. Both give "jenkins"."""
    return {str(a).removeprefix("app:") for a in (getattr(p, "affected_apps", None) or []) if a}


def problem_root(p: Any) -> str:
    """The root to count a problem under: the operator's actual root when the root was rejected."""
    if getattr(p, "verdict", None) == "rejected":
        return str(getattr(p, "actual_root", None) or "")
    return str(p.root or "")


def problem_end(p: Any, alerts_by_id: dict[str, Any]) -> datetime | None:
    if p.status == "open":
        return None
    ends = [aware(alerts_by_id[a].ended_at) for a in (p.alerts or []) if a in alerts_by_id]
    if ends and all(e is not None for e in ends):
        return max(e for e in ends if e is not None)
    # Resolved, but its alerts were purged: count no longer than the match window.
    return aware(p.started_at) + MATCH_WINDOW


def _alert_app(component_id: str) -> str:
    return component_id.split("/", 1)[0]


def attribute(
    *,
    shared: dict[str, Any],
    known_apps: set[str],
    apps_using: dict[str, set[str]],
    tool_cis: dict[str, str],
    problems: Iterable[Any],
    alerts: Iterable[Any],
    incidents: Iterable[Any],
    our_inc_by_problem: dict[str, str],
    start: datetime,
    now: datetime,
    priority_by_problem: dict[str, int] | None = None,
) -> list[SharedIncident]:
    """Incidents caused by shared items that hit our apps, newest first.

    ``shared``: shared id -> item (needs ``name``, ``snow_ci``).
    ``known_apps``: our app ids (the ones in scope).
    ``apps_using``: shared id -> app ids that use the item.
    ``tool_cis``: ServiceNow CI of an app or component -> app id.
    ``problems``: ProblemRow-like (id, status, root, layer, started_at, affected_apps, alerts,
                  verdict, actual_root).
    ``alerts``: AlertRow-like (id, component_id, started_at, ended_at).
    ``incidents``: itsm Incident (number, sys_id, state, ci, short_description, opened_at,
                   priority, resolved_at, parent_sys_id) on tool and shared CIs.
    ``our_inc_by_problem``: problem id -> our INC number SENTINEL raised for it.
    ``priority_by_problem``: problem id -> priority of SENTINEL's incident request. A problem
    with none gets SENTINEL's own rule (P1 when it hit more than one app, else P2, as in
    jobs/correlate_jobs.py); a ServiceNow priority on the merged incident wins.
    """
    priority_by_problem = priority_by_problem or {}
    alerts = list(alerts)
    alerts_by_id = {a.id: a for a in alerts}
    shared_ci = {str(item.snow_ci): sid for sid, item in shared.items() if getattr(item, "snow_ci", None)}
    found: list[SharedIncident] = []

    # 1. SENTINEL problems rooted at a shared item.
    for p in problems:
        root = problem_root(p)
        if not root.startswith("shared/"):
            continue
        sid = root[7:]
        if sid not in shared:
            continue
        tools = problem_apps(p) & known_apps
        if not tools:
            continue
        started = aware(p.started_at)
        if started is None or started < start:
            continue
        item = shared[sid]
        found.append(SharedIncident(
            shared_id=sid,
            started_at=started,
            ended_at=problem_end(p, alerts_by_id),
            tools=tools,
            found_by=["sentinel"],
            our_inc=our_inc_by_problem.get(p.id, ""),
            priority=f"P{priority_by_problem[p.id]}" if p.id in priority_by_problem else ("P1" if len(problem_apps(p)) > 1 else "P2"),
            problem_id=p.id,
            what=f"SENTINEL problem: {getattr(item, 'name', sid)} ({p.layer}) affected {len(tools)} app(s)",
            status="open" if p.status == "open" else "resolved",
        ))

    incidents = [i for i in incidents if aware(getattr(i, "opened_at", None)) is not None]
    tool_incs = [i for i in incidents if i.ci in tool_cis]

    # 2 + 3. ServiceNow incidents on a shared item's CI.
    for inc in incidents:
        sid = shared_ci.get(inc.ci)
        if sid is None:
            continue
        opened = aware(inc.opened_at)
        if opened is None or opened < start:
            continue
        resolved = aware(getattr(inc, "resolved_at", None))
        if resolved is None and str(inc.state or "").strip().lower() in RESOLVED_STATES:
            resolved = opened
        end_for_match = resolved or now
        users = apps_using.get(sid, set())
        tools: set[str] = set()
        sources: list[str] = []
        our_inc = ""

        # 3. Linked: one of our incidents is its parent or its child.
        linked = [
            t for t in tool_incs
            if (t.parent_sys_id and t.parent_sys_id == inc.sys_id)
            or (inc.parent_sys_id and inc.parent_sys_id == t.sys_id)
        ]
        if linked:
            sources.append("linked")
            tools.update(tool_cis[t.ci] for t in linked)
            our_inc = linked[0].number

        # 2. Overlap: an app that uses the item had an alert or an incident at the same time.
        lo, hi = opened - MATCH_WINDOW, end_for_match + MATCH_WINDOW
        hit = set()
        for a in alerts:
            app = _alert_app(a.component_id)
            if app not in users:
                continue
            a_start, a_end = aware(a.started_at), aware(a.ended_at) or now
            if a_start is not None and a_start <= hi and a_end >= lo:
                hit.add(app)
        for t in tool_incs:
            app = tool_cis[t.ci]
            t_open = aware(t.opened_at)
            if app in users and t_open is not None and lo <= t_open <= hi:
                hit.add(app)
        if hit:
            sources.append("owner_inc")
            tools.update(hit)

        row = SharedIncident(
            shared_id=sid,
            started_at=opened,
            ended_at=resolved,
            tools=tools,
            found_by=sources,
            priority=priority_label(getattr(inc, "priority", "")),
            our_inc=our_inc,
            owner_inc=inc.number,
            owner_inc_sys_id=inc.sys_id,
            what=str(inc.short_description or ""),
            status="resolved" if resolved else "open",
        )
        twin = _same_incident(found, row)
        if twin is not None:
            _merge(twin, row)
            continue
        if not sources:
            # An incident on the shared item that hit none of our apps: not ours to count.
            continue
        found.append(row)

    found.sort(key=lambda r: r.started_at, reverse=True)
    return found


def _same_incident(rows: list[SharedIncident], new: SharedIncident) -> SharedIncident | None:
    """A SENTINEL problem on the same item that started within the match window (not yet
    merged with another ServiceNow incident)."""
    best: SharedIncident | None = None
    for r in rows:
        if r.shared_id != new.shared_id or r.owner_inc or "sentinel" not in r.found_by:
            continue
        gap = abs((r.started_at - new.started_at).total_seconds())
        if gap <= MATCH_WINDOW.total_seconds() and (best is None or gap < abs((best.started_at - new.started_at).total_seconds())):
            best = r
    return best


def _merge(into: SharedIncident, other: SharedIncident) -> None:
    for s in other.found_by:
        into.add_source(s)
    # The ServiceNow incident on the shared CI lines up with the SENTINEL problem, which is
    # itself an issue on our apps: that is the "owner_inc" overlap.
    into.add_source("owner_inc")
    into.tools |= other.tools
    # The owner team's ServiceNow priority is the official one when it has one.
    into.priority = other.priority or into.priority
    into.owner_inc = into.owner_inc or other.owner_inc
    into.owner_inc_sys_id = into.owner_inc_sys_id or other.owner_inc_sys_id
    into.our_inc = into.our_inc or other.our_inc
    if other.what:
        into.what = other.what
    if into.ended_at is not None and other.ended_at is None and other.status == "open":
        into.ended_at = None
        into.status = "open"
    elif into.ended_at is not None and other.ended_at is not None:
        into.ended_at = max(into.ended_at, other.ended_at)


def summarise(rows: list[SharedIncident], shared_ids: Iterable[str], now: datetime) -> dict[str, dict[str, Any]]:
    """Per shared id: incident count, P1 count, minutes, apps hit, last incident."""
    out: dict[str, dict[str, Any]] = {
        sid: {"incidents": 0, "p1": 0, "p2": 0, "minutes": 0, "tools": [], "last_at": None} for sid in shared_ids
    }
    tools: dict[str, set[str]] = {sid: set() for sid in out}
    for r in rows:
        s = out.get(r.shared_id)
        if s is None:
            continue
        s["incidents"] += 1
        s["p1"] += 1 if r.priority == "P1" else 0
        s["p2"] += 1 if r.priority == "P2" else 0
        s["minutes"] += r.minutes(now)
        tools[r.shared_id] |= r.tools
        ts = r.started_at.isoformat().replace("+00:00", "Z")
        if s["last_at"] is None or ts > s["last_at"]:
            s["last_at"] = ts
    for sid, t in tools.items():
        out[sid]["tools"] = sorted(t)
    return out
