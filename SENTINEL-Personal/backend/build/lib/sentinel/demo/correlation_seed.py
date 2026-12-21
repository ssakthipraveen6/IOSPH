"""stg_demo sample data for correlation, the dependency map and drift (plan section C6b).

Five problems are built by running the real correlate engine over seeded alerts, changes and
host file changes, so their candidates, scores, reasons, at-risk apps and likely changes are
what production would show. Only the id, the status and the operator verdict are set here.

Discovered links and agent rows cover every drift finding the stg_demo environment can show.
Node ids come from the demo inventory through the dependency-map helpers, never hand-typed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, or_
from sqlalchemy.orm import Session

from sentinel.alerts.engine import Alert, AlertRow
from sentinel.changes_store import HostChange, HostChangeRow
from sentinel.correlate.engine import ProblemRow, correlate
from sentinel.correlate.missed import MissedDetectionRow
from sentinel.fleet import AgentRow
from sentinel.inventory.depmap import DependencyMap, Link, avi_node, build_dependency_map, host_node, nas_node
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.links import DiscoveredLinkRow, record_links
from sentinel.inventory.loader import Inventory
from sentinel.itsm.models import Change, ChangeRow

PROBLEM_IDS = ("demo-prb-nas", "demo-prb-change", "demo-prb-vip", "demo-prb-host", "demo-prb-ldap", "demo-prb-k8s")
DEMO_IP_PREFIX = "198.51.100."


@dataclass
class _Scenario:
    problem_id: str
    status: str  # "open" or "resolved"
    verdict: str | None
    started: datetime
    alerts: list[tuple[str, str, int, str, float]]  # (rule, component, minutes after start, severity, value)
    changes: list[ChangeRow] = field(default_factory=list)
    host_changes: list[HostChangeRow] = field(default_factory=list)
    ldap_slow: set[str] = field(default_factory=set)
    nas_slow: set[str] = field(default_factory=set)
    vip_local_stats: dict[str, dict[str, float]] = field(default_factory=dict)
    resolved_after_min: int = 45
    k8s_events: list[dict] = field(default_factory=list)
    actual_root: str | None = None  # with verdict "rejected": what really caused it


def _change(number: str, ci: str, text: str, state: str, start: datetime, minutes: int, closed: bool = True) -> ChangeRow:
    return ChangeRow(
        number=number, ci=ci, short_description=text, state=state,
        planned_start=start, planned_end=start + timedelta(minutes=minutes),
        actual_start=start if closed else None,
        actual_end=start + timedelta(minutes=minutes) if closed else None,
        closed_at=start + timedelta(minutes=minutes) if closed else None,
    )


def _scenarios(inv: Inventory, now: datetime) -> list[_Scenario]:
    ci = {cid: c.snow_ci for cid, c in inv.components.items()}
    nas_ci = inv.shared["demo-nas-emea"].snow_ci
    t_nas = now - timedelta(minutes=28)
    t_chg = now - timedelta(minutes=14)
    t_vip = now - timedelta(days=2, hours=3)
    t_host = now - timedelta(days=4, hours=6)
    t_ldap = now - timedelta(days=6, hours=2)
    return [
        # P1: the shared NAS filer is slow; Jenkins and Artifactory degrade, Bitbucket is at risk.
        _Scenario(
            "demo-prb-nas", "open", None, t_nas,
            alerts=[
                ("nas_latency_high", "shared/demo-nas-emea", 0, "critical", 48.0),
                ("disk_io_wait_high", "demo-jenkins/controller-2", 2, "warning", 31.0),
                ("disk_io_wait_high", "demo-jenkins/controller-1", 4, "warning", 27.5),
                ("api_latency_high", "demo-artifactory/app", 5, "critical", 2400.0),
                ("url_slow", "demo-jenkins/url", 8, "warning", 3100.0),
                ("url_slow", "demo-artifactory/url", 10, "warning", 2800.0),
            ],
            changes=[
                _change("DEMO-CHG-101", nas_ci, "NAS filer firmware update (Demo NAS Filer EMEA)", "Closed", t_nas - timedelta(minutes=70), 52),
                _change("DEMO-CHG-102", nas_ci, "NAS snapshot schedule change", "Closed", t_nas - timedelta(hours=6), 30),
                _change("DEMO-CHG-103", nas_ci, "NAS controller failover test", "Scheduled", now + timedelta(days=1, hours=2), 60, closed=False),
            ],
            nas_slow={"demo-nas-emea"},
        ),
        # P2: a Bitbucket change finished 6 minutes before Bitbucket started failing.
        _Scenario(
            "demo-prb-change", "open", None, t_chg,
            alerts=[
                ("http_5xx_rate_high", "demo-bitbucket/app", 0, "critical", 12.5),
                ("url_down", "demo-bitbucket/url", 3, "critical", 0.0),
            ],
            changes=[
                _change("DEMO-CHG-104", ci["demo-bitbucket/app"], "Bitbucket 8.19 upgrade on app nodes", "Closed", t_chg - timedelta(minutes=41), 35),
            ],
        ),
        # Edge: the Avi VIP is slow while the localhost probe on the controllers is normal.
        _Scenario(
            "demo-prb-vip", "resolved", "confirmed", t_vip,
            alerts=[
                ("avi_vs_latency_high", "demo-jenkins/vip", 0, "critical", 1850.0),
                ("url_slow", "demo-jenkins/url", 2, "warning", 4200.0),
                ("http_queue_high", "demo-jenkins/controller-1", 6, "warning", 140.0),
            ],
            changes=[
                _change("DEMO-CHG-105", ci["demo-jenkins/vip"], "Avi SE group resize", "Closed", t_vip - timedelta(minutes=95), 40),
                _change("DEMO-CHG-106", ci["demo-jenkins/vip"], "Emergency: revert Avi SE group resize", "Closed", t_vip + timedelta(minutes=25), 15),
            ],
            vip_local_stats={"demo-jenkins/vip": {"vip_p95_ms": 1850.0, "vip_baseline_ms": 210.0, "local_p95_ms": 190.0, "local_baseline_ms": 180.0}},
            resolved_after_min=42,
        ),
        # Host: two apps on one VM alert; the engine blames the shared VM, the operator marked it wrong
        # (the real cause was the SonarQube config change listed on the timeline).
        _Scenario(
            "demo-prb-host", "resolved", "rejected", t_host,
            alerts=[
                ("jvm_heap_high", "demo-sonarqube/app", 0, "critical", 96.0),
                ("url_slow", "demo-nexusiq/server", 3, "warning", 2600.0),
            ],
            host_changes=[
                HostChangeRow(id="demo-hc-101", host="demo-sq-app-05", app="demo-sonarqube", component="demo-sonarqube/app",
                              path="/opt/sonarqube/conf/sonar.properties", change="modified", at=t_host - timedelta(minutes=9)),
            ],
            resolved_after_min=75,
            actual_root="demo-sonarqube/app",
        ),
        # Network: corporate LDAP slow; sign-ins fail on three apps (7 alerts folded into one problem).
        _Scenario(
            "demo-prb-ldap", "resolved", "confirmed", t_ldap,
            alerts=[
                ("ldap_bind_latency_high", "shared/demo-corp-ldap", 0, "critical", 3200.0),
                ("auth_failures_high", "demo-jenkins/oc", 1, "warning", 41.0),
                ("auth_failures_high", "demo-jenkins/controller-1", 2, "warning", 38.0),
                ("url_login_failed", "demo-jenkins/url", 3, "critical", 0.0),
                ("auth_failures_high", "demo-bitbucket/app", 4, "warning", 55.0),
                ("url_login_failed", "demo-bitbucket/url", 6, "critical", 0.0),
                ("url_login_failed", "demo-sonarqube/url", 9, "critical", 0.0),
            ],
            ldap_slow={"demo-corp-ldap"},
            resolved_after_min=55,
        ),
        # Kubernetes: build pods cannot mount their workspace volume on the shared filer.
        _Scenario(
            "demo-prb-k8s", "resolved", "confirmed", now - timedelta(days=2, hours=3),
            alerts=[
                ("k8s_pods_pending", "demo-jenkins/k8s", 0, "warning", 14.0),
                ("jenkins_queue_blocked", "demo-jenkins/controller-1", 4, "critical", 62.0),
            ],
            k8s_events=[{"namespace": "ci-jenkins", "reason": "FailedMount", "nas_shared": "demo-nas-emea",
                         "at": now - timedelta(days=2, hours=3, minutes=1)}],
            resolved_after_min=38,
        ),
    ]


def _run(sc: _Scenario, inv: Inventory, graph: DependencyGraph, dep_map: DependencyMap, s: Session) -> ProblemRow:
    """Seed one scenario's alerts, changes and host changes, and correlate them with the real engine."""
    alerts: list[Alert] = []
    end = sc.started + timedelta(minutes=sc.resolved_after_min) if sc.status == "resolved" else None
    for i, (rule, comp, after, sev, value) in enumerate(sc.alerts, 1):
        alerts.append(Alert(
            id=f"{sc.problem_id}-a{i}", rule_id=rule, component_id=comp,
            started_at=sc.started + timedelta(minutes=after), ended_at=None,
            severity=sev, last_value=value,  # type: ignore[arg-type]
        ))
    for row in sc.changes:
        s.merge(row)
    for hc in sc.host_changes:
        s.merge(hc)

    at = max(a.started_at for a in alerts) + timedelta(minutes=1)
    changes = [
        Change(c.number, c.ci, c.short_description, c.state, c.planned_start, c.planned_end, c.actual_start, c.actual_end, c.closed_at)
        for c in sc.changes
    ]
    host_changes = [HostChange(host=h.host, app=h.app, component=h.component, path=h.path, change=h.change, at=h.at) for h in sc.host_changes]
    problems = correlate(
        alerts, graph, changes, at, inventory=inv, host_changes=host_changes,
        vip_local_stats=sc.vip_local_stats or None, nas_slow_shared=sc.nas_slow or None,
        ldap_slow_shared=sc.ldap_slow or None, k8s_events=sc.k8s_events or None, dep_map=dep_map, settings=inv.correlation,
    )
    if len(problems) != 1:
        raise RuntimeError(f"demo scenario {sc.problem_id} produced {len(problems)} problems, expected 1")
    p = problems[0]

    for a in alerts:
        s.merge(AlertRow(
            id=a.id, rule_id=a.rule_id, component_id=a.component_id, started_at=a.started_at,
            ended_at=end, severity=a.severity, last_value=a.last_value,
        ))
    return ProblemRow(
        id=sc.problem_id, status=sc.status, root=p.root, layer=p.layer, confidence=p.confidence,
        candidates=[{"component_id": c.component_id, "score": c.score, "reasons": c.reasons} for c in p.candidates],
        affected_components=p.affected_components, affected_apps=p.affected_apps, at_risk_apps=p.at_risk_apps,
        started_at=p.started_at, likely_change=p.likely_change, alerts=p.alerts, folded_alerts=p.folded_alerts,
        verdict=sc.verdict, actual_root=sc.actual_root,
    )


def _links(inv: Inventory) -> tuple[list[Link], list[Link]]:
    """Fresh and stale discovered links. Each one exists to show something on the map or drift report."""
    jenkins_vs = avi_node(inv.components["demo-jenkins/vip"].hosts[0])
    quality_vs = avi_node(inv.components["demo-sonarqube/vip"].hosts[0])
    github_vs = avi_node(inv.components["demo-github/vip"].hosts[0])
    fresh = [
        # Pool members of the Jenkins VS. One is reported by IP, which the map resolves to its host name.
        Link(jenkins_vs, host_node("demo-jnk-ctl-01"), "routes_to", "avi"),
        Link(jenkins_vs, f"host:{inv.host_ip['demo-jnk-ctl-02']}", "routes_to", "avi"),
        # In no hosts file: avi_member_not_in_inventory.
        Link(jenkins_vs, host_node("demo-jnk-ctl-04"), "routes_to", "avi"),
        # The quality VS fronts SonarQube and Nexus IQ. demo-frt-ssc-01 is listed only under
        # Fortify: avi_member_other_app.
        Link(quality_vs, host_node("demo-sq-app-05"), "routes_to", "avi"),
        Link(quality_vs, host_node("demo-niq-srv-01"), "routes_to", "avi"),
        Link(quality_vs, host_node("demo-frt-ssc-01"), "routes_to", "avi"),
        # Bitbucket mounts the shared filer directly (seen by the probe).
        Link(host_node("demo-bb-app-01"), "shared/demo-nas-emea", "mounts", "probe"),
        # Probe connections: Jenkins -> Artifactory is declared; Bitbucket -> Artifactory is not
        # (undeclared_dependency); two Jenkins controllers talk to an address in no hosts file (unknown_peer).
        Link(host_node("demo-jnk-ctl-01"), host_node("demo-art-app-01"), "connects_to", "probe", 0.9),
        Link(host_node("demo-bb-app-01"), host_node("demo-art-app-01"), "connects_to", "probe", 0.9),
        Link(host_node("demo-jnk-ctl-01"), f"ip:{DEMO_IP_PREFIX}77", "connects_to", "probe", 0.9),
        Link(host_node("demo-jnk-ctl-02"), f"ip:{DEMO_IP_PREFIX}77", "connects_to", "probe", 0.9),
        # The Jenkins build cluster namespace mounts the Artifactory export (k8s PV -> NFS).
        Link("k8s:demo-k8s-build/ci-jenkins", nas_node("/vol/demo_artifactory"), "mounts", "k8s", 0.9),
        # Service map from traces: Bitbucket calls Artifactory (not in depends_on_apps).
        Link("app:demo-bitbucket", "app:demo-artifactory", "calls", "traces", 0.9),
        Link("app:demo-jenkins", "app:demo-artifactory", "calls", "traces", 0.9),
    ]
    # The GitHub VS was last seen with a member long ago: stale_link, and avi_vs_no_members.
    stale = [Link(github_vs, host_node("demo-gh-srv-01"), "routes_to", "avi")]
    return fresh, stale


def _agent_states() -> dict[str, tuple[str, str]]:
    """host -> (app, state) for the hosts whose agent is not reporting."""
    return {
        "demo-jnk-lnx-19": ("demo-jenkins", "silent"),
        "demo-art-app-09": ("demo-artifactory", "silent"),
        "demo-sq-app-04": ("demo-sonarqube", "never_reported"),
    }


def host_apps(inv: Inventory) -> dict[str, str]:
    """First app that lists each host (for agent rows)."""
    out: dict[str, str] = {}
    for app_id, app in sorted(inv.apps.items()):
        for comp in app.components:
            for h in comp.hosts if comp.kind in ("server", "database") else ():
                out.setdefault(h, app_id)
        for grp in app.node_groups:
            for h in grp.hosts:
                out.setdefault(h, app_id)
    return out


def apply_agent_states(s: Session, inv: Inventory) -> int:
    """Mark the demo agents that drift should report as silent or never reported."""
    n = 0
    for host, (app, state) in _agent_states().items():
        row = s.get(AgentRow, host)
        if row is None:
            continue
        row.app = app
        row.state = state
        if state == "never_reported":
            row.first_seen = None
            row.last_seen = None
            row.agent_version = None
        n += 1
    return n


# Verdict history for the tuning panel: (reasons on the chosen root, verdict, real root when wrong).
# Changes and VIP checks were nearly always right; "started first" alone was often wrong.
_HISTORY: list[tuple[list[str], str, str | None]] = (
    [(["started first", "change DEMO-CHG-0{n} finished 12 min before"], "confirmed", None)] * 8
    + [(["depends_on", "started first"], "confirmed", None)] * 6
    + [(["VIP slow while localhost probe normal (network/avi)"], "confirmed", None)] * 3
    + [(["started first"], "rejected", "shared/demo-nas-emea")] * 4
    + [(["started first"], "confirmed", None)] * 2
    + [(["host file change /etc/hosts (modified)"], "rejected", "demo-jenkins/db")] * 2
    + [(["3 alerting apps sit on host demo-sq-app-05 (3 of the 4 apps that use it); no alert of its own"], "confirmed", None)] * 2
)
HISTORY_PREFIX = "demo-prb-hist-"

# ServiceNow incidents SENTINEL had no problem for (management "Missed by SENTINEL").
_MISSED = [
    ("DEMO-INC-201", "demo-bitbucket/db", 30, "Bitbucket DB replication lag reported by users"),
    ("DEMO-INC-202", "demo-artifactory/app", 54, "Artifactory remote repo timeouts to Maven Central"),
    ("DEMO-INC-203", "shared/demo-nas-emea", 200, "NAS EMEA snapshot reserve full"),
]


def _history(inv: Inventory, now: datetime) -> list[ProblemRow]:
    roots = ["demo-jenkins/controller-1", "demo-artifactory/app", "demo-bitbucket/app", "demo-sonarqube/app", "demo-jenkins/vip"]
    roots = [r for r in roots if r in inv.components] or sorted(inv.components)[:3]
    rows = []
    for i, (reasons, verdict, actual) in enumerate(_HISTORY):
        root = roots[i % len(roots)]
        rows.append(ProblemRow(
            id=f"{HISTORY_PREFIX}{i + 1:02d}", status="resolved", root=root, layer="app",
            confidence=round(min(0.99, 0.5 + 0.1 * len(reasons)), 2),
            candidates=[{"component_id": root, "score": 6.0 + 2 * len(reasons), "reasons": [r.replace("{n}", str(i % 9 + 1)) for r in reasons]}],
            affected_components=[root], affected_apps=[f"app:{root.split('/', 1)[0]}"], at_risk_apps=[],
            started_at=now - timedelta(days=3 + i * 3, hours=i % 7), likely_change=None, alerts=[], folded_alerts=1,
            verdict=verdict, actual_root=actual,
        ))
    return rows


def _missed(inv: Inventory, now: datetime) -> list[MissedDetectionRow]:
    out = []
    for number, comp, hours_ago, text in _MISSED:
        if comp.startswith("shared/"):
            item = inv.shared.get(comp[7:])
            ci, app = (item.snow_ci if item else None) or comp, None
        else:
            c = inv.components.get(comp)
            ci, app = (c.snow_ci if c else None) or comp, comp.split("/", 1)[0]
        out.append(MissedDetectionRow(
            incident=number, ci=ci, app=app, component=comp, opened_at=now - timedelta(hours=hours_ago),
            short_description=text, checked_at=now,
        ))
    return out


def seed_correlation(s: Session, inv: Inventory, now: datetime) -> dict[str, int]:
    """Seed the correlation demo data. Call after the agent rows exist."""
    fresh, stale = _links(inv)
    record_links(s, stale, now - timedelta(days=inv.correlation.link_max_age_days + 5))
    record_links(s, fresh, now)
    s.flush()

    graph = DependencyGraph(inv)
    dep_map = build_dependency_map(inv, fresh, now=now, max_age_days=inv.correlation.link_max_age_days)
    scenarios = _scenarios(inv, now)
    rows = [_run(sc, inv, graph, dep_map, s) for sc in scenarios]
    for row in rows:
        s.merge(row)
    history = _history(inv, now)
    for row in history:
        s.merge(row)
    missed = _missed(inv, now)
    for m in missed:
        s.merge(m)
    return {
        "correlation_problems": len(rows),
        "verdict_history": len(history),
        "missed_incidents": len(missed),
        "correlation_alerts": sum(len(sc.alerts) for sc in scenarios),
        "correlation_changes": sum(len(sc.changes) for sc in scenarios),
        "discovered_links": len(fresh) + len(stale),
        "agents_not_reporting": apply_agent_states(s, inv),
    }


def purge_correlation(s: Session) -> dict[str, int]:
    """Delete discovered links that point at demo nodes (their ids are not demo-*)."""
    res = s.execute(delete(DiscoveredLinkRow).where(or_(
        DiscoveredLinkRow.src.like("%demo-%"),
        DiscoveredLinkRow.dst.like("%demo-%"),
        DiscoveredLinkRow.dst.like(f"%{DEMO_IP_PREFIX}%"),
    )))
    gone = s.execute(delete(MissedDetectionRow).where(MissedDetectionRow.incident.like("DEMO-%")))
    return {"discovered_links": int(res.rowcount or 0), "missed_detections": int(gone.rowcount or 0)}

