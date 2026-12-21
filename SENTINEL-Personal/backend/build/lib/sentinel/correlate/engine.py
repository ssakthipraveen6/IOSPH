from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
import uuid

from sqlalchemy import Float, Integer, JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.alerts.engine import Alert
from sentinel.db import Base, UtcDateTime
from sentinel.correlate.settings import CorrelationSettings
from sentinel.inventory.depmap import DependencyMap
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.itsm.models import Change

Layer = Literal["network", "edge", "host", "storage", "database", "app", "change"]

_KIND_TO_LAYER: dict[str, Layer] = {
    "avi_vs": "edge",
    "url": "edge",
    "server": "host",
    "k8s_cluster": "host",
    "nas_share": "storage",
    "database": "database",
    "custom_check": "app",
}


@dataclass
class Candidate:
    component_id: str
    score: float
    reasons: list[str] = field(default_factory=list)


@dataclass
class Problem:
    id: str
    status: Literal["open", "resolved"]
    root: str
    layer: Layer
    confidence: float
    candidates: list[Candidate]
    affected_components: list[str]
    affected_apps: list[str]
    at_risk_apps: list[str]
    started_at: datetime
    likely_change: str | None
    alerts: list[str]
    folded_alerts: int
    verdict: Literal["confirmed", "rejected"] | None = None


class ProblemRow(Base):
    """PostgreSQL storage for correlated problems."""

    __tablename__ = "problems"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    root: Mapped[str] = mapped_column(Text, nullable=False)
    layer: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    affected_components: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    affected_apps: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    at_risk_apps: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    likely_change: Mapped[str | None] = mapped_column(Text, nullable=True)
    alerts: Mapped[list[str]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)
    folded_alerts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    verdict: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When an operator rejects the root, the item that really caused the problem.
    actual_root: Mapped[str | None] = mapped_column(Text, nullable=True)


_NODE_KIND_TO_LAYER: dict[str, Layer] = {"host": "host", "avi": "edge", "nas": "storage"}
_SHARED_KIND_TO_LAYER: dict[str, Layer] = {
    "nas_filer": "storage",
    "avi_controller": "edge",
    "db_cluster": "database",
    "k8s_cluster": "host",
    "ldap": "network",
    "sso": "network",
}


def _app_of(cid: str) -> str:
    return cid.split("/", 1)[0]


def _snow_ci(cid: str, inventory: Inventory | None) -> str | None:
    """ServiceNow CI of a component or of a shared item ("shared/<id>")."""
    if inventory is None:
        return None
    if cid in inventory.components:
        return inventory.components[cid].snow_ci
    if cid.startswith("shared/") and cid[7:] in inventory.shared:
        return inventory.shared[cid[7:]].snow_ci
    return None


def _connected(a: str, b: str, graph: DependencyGraph) -> bool:
    return b in graph.depends_on(a) or a in graph.depends_on(b)


def _aware(dt: datetime) -> datetime:
    from datetime import timezone

    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def change_relation(chg: Change, at: datetime, lookback_s: float) -> tuple[str, float] | None:
    """How a change relates to an outage that started at ``at``.

    Returns ``("in_progress", minutes_since_start)`` when it started within ``lookback_s``
    before ``at`` and was not closed before ``at``; ``("finished", minutes_since_close)``
    when it closed within ``lookback_s`` before ``at``; else ``None``.
    """
    at_u = _aware(at)
    state = (chg.state or "").strip().lower()
    started = chg.actual_start or (chg.planned_start if state in ("implement", "review") else None)
    not_closed = chg.closed_at is None or _aware(chg.closed_at) > at_u
    if started is not None and not_closed:
        diff = (at_u - _aware(started)).total_seconds()
        if 0 <= diff <= lookback_s:
            return ("in_progress", diff / 60.0)
    if chg.closed_at is not None:
        diff = (at_u - _aware(chg.closed_at)).total_seconds()
        if 0 <= diff <= lookback_s:
            return ("finished", diff / 60.0)
    return None


def _match_changes_for_ci(
    ci: str | None,
    changes: list[Change],
    at: datetime,
    lookback_s: float,
) -> tuple[Change | None, list[str]]:
    """Return the most likely Change matching ``ci`` (in-progress preferred) and reason texts."""
    if not ci:
        return None, []
    in_prog: Change | None = None
    finished: Change | None = None
    reasons: list[str] = []
    for chg in changes:
        if chg.ci != ci:
            continue
        rel = change_relation(chg, at, lookback_s)
        if rel is None:
            continue
        kind, mins = rel
        if kind == "in_progress":
            reasons.append(f"change {chg.number} in progress, started {int(mins)} min before")
            in_prog = chg
        else:
            reasons.append(f"change {chg.number} finished {int(mins)} min before")
            finished = chg
    return in_prog or finished, reasons


def _comp_is_on(cid: str, inventory: Inventory | None, switches: Any) -> bool:
    if switches is not None and not switches.is_on("component", cid):
        return False
    if inventory is not None:
        app_id = _app_of(cid)
        app_obj = inventory.apps.get(app_id)
        if app_obj is not None and not app_obj.enabled:
            return False
        comp_obj = inventory.components.get(cid)
        if comp_obj is not None and not comp_obj.enabled:
            return False
    return True


def _rule_on(switches: Any, rule: str) -> bool:
    return switches is None or switches.is_on("correlation_rule", rule)


def _apps_using_shared(inventory: Inventory, shared_id: str) -> set[str]:
    """Apps that list the shared item under ``shared:`` or have a component that depends on it."""
    key = f"shared/{shared_id}"
    return {
        app_id
        for app_id, app in inventory.apps.items()
        if shared_id in app.shared or any(key in c.depends_on for c in app.components)
    }


class _Context:
    """What one correlation run knows about the dep_map, used by the grouping and scoring steps."""

    def __init__(self, graph: DependencyGraph, dep_map: DependencyMap | None, cfg: CorrelationSettings) -> None:
        self.graph = graph
        self.dep_map = dep_map
        self.cfg = cfg
        self._needs: dict[str, set[str]] = {}

    def node(self, cid: str) -> str | None:
        return self.dep_map.node_for(cid) if self.dep_map is not None else None

    def needs(self, cid: str) -> set[str]:
        """Map nodes the alerting item needs (empty without an dependency map)."""
        if cid not in self._needs:
            n = self.node(cid)
            self._needs[cid] = self.dep_map.needs(n) if (self.dep_map is not None and n) else set()
        return self._needs[cid]

    def related(self, a: str, b: str) -> bool:
        if a == b or _connected(a, b, self.graph):
            return True
        if self.dep_map is None:
            return False
        na, nb = self.node(a), self.node(b)
        if not na or not nb:
            return False
        if nb in self.needs(a) or na in self.needs(b):
            return True
        kinds = set(self.cfg.group_on_common)
        if not kinds:
            return False
        common = self.needs(a) & self.needs(b)
        return any(self.dep_map.nodes[c].kind in kinds for c in common if c in self.dep_map.nodes)

    def impacted(self, cid: str) -> set[str]:
        """Alert ids (component ids, app ids and "app:<id>") that depend on ``cid``."""
        out = set(self.graph.impacted(cid))
        n = self.node(cid)
        if self.dep_map is not None and n:
            for x in self.dep_map.needed_by(n):
                if x.startswith("app:"):
                    out.add(x)
                    out.add(x[4:])
                elif x.startswith("group:"):
                    out.add(x[6:])
                else:
                    out.add(x)
        return out


def _shared_problem(
    keep_id,
    shared_id: str,
    layer: Layer,
    reason: str,
    claimed: list[Alert],
    cfg: CorrelationSettings,
    users: set[str],
    inventory: Inventory,
    changes: list[Change],
    switches: Any,
) -> Problem:
    """One problem for a shared item and the alerts of the apps that use it.

    The shared item is the root. The alerting components follow as lower candidates, so the
    operator sees which one broke first. Apps that use the item but have no alert yet are at
    risk. A ServiceNow change on the item that closed shortly before is the likely change.
    """
    root = f"shared/{shared_id}"
    started_at = min(a.started_at for a in claimed)
    reasons = [reason]
    likely_change: str | None = None
    item = inventory.shared.get(shared_id)
    if item is not None and item.snow_ci:
        matched, chg_reasons = _match_changes_for_ci(
            item.snow_ci, changes, started_at, cfg.change_lookback_minutes * 60
        )
        if matched is not None:
            reasons.extend(chg_reasons)
            likely_change = matched.number

    first_by_comp: dict[str, datetime] = {}
    for a in claimed:
        if a.component_id != root and (a.component_id not in first_by_comp or a.started_at < first_by_comp[a.component_id]):
            first_by_comp[a.component_id] = a.started_at
    first_at = min(first_by_comp.values(), default=None)
    others = [
        Candidate(
            component_id=cid,
            score=cfg.weights.started_first if at == first_at else 0.0,
            reasons=["started first"] if at == first_at else [f"alert on an app that uses {root}"],
        )
        for cid, at in first_by_comp.items()
    ]
    others.sort(key=lambda c: (-c.score, first_by_comp[c.component_id], c.component_id))

    alerting_apps = {_app_of(a.component_id) for a in claimed if not a.component_id.startswith("shared/")}
    at_risk = sorted(
        f"app:{app}"
        for app in users - alerting_apps
        if inventory.apps[app].enabled and (switches is None or switches.is_on("app", app))
    )
    return Problem(
        id=keep_id(root),
        status="open",
        root=root,
        layer=layer,
        confidence=cfg.confidence.shared_rule,
        candidates=[Candidate(component_id=root, score=20.0, reasons=reasons), *others],
        affected_components=sorted({a.component_id for a in claimed}),
        affected_apps=sorted(f"app:{app}" for app in alerting_apps),
        at_risk_apps=at_risk,
        started_at=started_at,
        likely_change=likely_change,
        alerts=[a.id for a in claimed],
        folded_alerts=len(claimed),
    )


def correlate(
    firing: list[Alert],
    graph: DependencyGraph,
    changes: list[Change],
    now: datetime,
    inventory: Inventory | None = None,
    existing: list[Problem] | None = None,
    switches: Any = None,
    host_changes: list[Any] | None = None,
    vip_local_stats: dict[str, dict[str, float]] | None = None,
    nas_slow_shared: set[str] | None = None,
    k8s_events: list[dict[str, Any]] | None = None,
    ldap_slow_shared: set[str] | None = None,
    sso_slow_shared: set[str] | None = None,
    dep_map: DependencyMap | None = None,
    settings: CorrelationSettings | None = None,
    anomalies: list[Any] | None = None,
) -> list[Problem]:
    """Group related alerts that start close together into Problems with ranked root candidates.

    Shared-item rules (LDAP, NAS, Kubernetes volume mounts) each take only the alerts of the
    apps that use that item; every other alert is still grouped on its own. With an dep_map
    map, items are also related through servers, Avi virtual services and NAS exports, and a
    silent shared item that several alerting apps sit on is offered as a candidate root.
    """
    cfg = settings or (inventory.correlation if inventory is not None else CorrelationSettings())
    if not _rule_on(switches, "default"):
        return list(existing or [])
    active_firing = [a for a in firing if _comp_is_on(a.component_id, inventory, switches)]
    if not active_firing:
        return list(existing or [])
    existing_by_root = {p.root: p for p in (existing or []) if p.status == "open"}

    def _keep_id(root: str) -> str:
        # Reuse the open problem for the same root so each run updates it instead of opening a duplicate.
        prev = existing_by_root.get(root)
        return prev.id if prev else str(uuid.uuid4())

    problems: list[Problem] = []
    remaining = list(active_firing)

    def _claim(shared_id: str, min_apps: int, layer: Layer, reason_fn) -> None:
        nonlocal remaining
        if inventory is None:
            return
        users = _apps_using_shared(inventory, shared_id)
        if dep_map is not None and f"shared/{shared_id}" in dep_map.nodes:
            # Also apps that reach it through servers, exports or Kubernetes volumes.
            users |= {a for a in dep_map.apps_using(f"shared/{shared_id}", through_apps=False) if a in inventory.apps}
        claimed = [a for a in remaining if _app_of(a.component_id) in users or a.component_id == f"shared/{shared_id}"]
        apps = {_app_of(a.component_id) for a in claimed if not a.component_id.startswith("shared/")}
        if not claimed or len(apps) < min_apps:
            return
        problems.append(_shared_problem(
            _keep_id, shared_id, layer, reason_fn(len(apps)), claimed, cfg, users, inventory, changes, switches,
        ))
        taken = {a.id for a in claimed}
        remaining = [a for a in remaining if a.id not in taken]

    # Shared LDAP slow while several dependent apps degrade.
    if _rule_on(switches, "ldap_shared") and ldap_slow_shared:
        for sid in sorted(ldap_slow_shared):
            _claim(sid, cfg.shared_min_apps, "network", lambda n: f"LDAP latency elevated across {n} apps")

    # Shared SSO slow while several dependent apps degrade.
    if _rule_on(switches, "sso_shared") and sso_slow_shared:
        for sid in sorted(sso_slow_shared):
            _claim(sid, cfg.shared_min_apps, "network", lambda n: f"SSO slow across {n} apps")

    # Kubernetes FailedMount / ProvisioningFailed pointing at a shared NAS.
    if _rule_on(switches, "k8s_volume_mount") and k8s_events:
        for ev in k8s_events:
            if ev.get("reason") in ("FailedMount", "ProvisioningFailed") and ev.get("nas_shared"):
                reason = f"K8s {ev['reason']} on shared/{ev['nas_shared']}"
                _claim(str(ev["nas_shared"]), 1, "storage", lambda _n, r=reason: r)

    # Shared NAS slow across several apps.
    if _rule_on(switches, "shared_nas") and nas_slow_shared:
        for sid in sorted(nas_slow_shared):
            _claim(sid, cfg.shared_min_apps, "storage", lambda n: f"NAS latency elevated on {n} apps")

    ctx = _Context(graph, dep_map, cfg)
    window_s = cfg.group_window_minutes * 60
    groups: list[list[Alert]] = []
    for al in sorted(remaining, key=lambda a: a.started_at):
        placed = False
        for grp in groups:
            if any(
                abs((al.started_at - g.started_at).total_seconds()) <= window_s and ctx.related(al.component_id, g.component_id)
                for g in grp
            ):
                grp.append(al)
                placed = True
                break
        if not placed:
            groups.append([al])

    for grp in groups:
        problems.append(_problem_for_group(grp, ctx, changes, inventory, switches, host_changes, vip_local_stats, existing_by_root))
    if anomalies and dep_map is not None:
        from sentinel.correlate.rootcause import rank as rank_causes

        for prob in problems:
            if not prob.affected_apps:
                continue
            has_anom_alert = any(a.rule_id.startswith("anomaly/") for a in active_firing if a.id in prob.alerts)
            if not has_anom_alert:
                continue
            ranked = rank_causes(f"app:{prob.affected_apps[0]}", dep_map, anomalies, changes)
            for rc in ranked[:3]:
                cid = rc.node.split(":", 1)[-1] if ":" in rc.node else rc.node
                existing_cand = next((c for c in prob.candidates if c.component_id == cid), None)
                if existing_cand is not None:
                    existing_cand.reasons.append(f"anomaly_timing: {rc.evidence}")
                    existing_cand.score = round(existing_cand.score + rc.score, 2)
                else:
                    prob.candidates.append(Candidate(component_id=cid, score=rc.score, reasons=[f"anomaly_timing: {rc.evidence}"]))
            prob.candidates.sort(key=lambda c: c.score, reverse=True)

    return problems


def _problem_for_group(
    grp: list[Alert],
    ctx: _Context,
    changes: list[Change],
    inventory: Inventory | None,
    switches: Any,
    host_changes: list[Any] | None,
    vip_local_stats: dict[str, dict[str, float]] | None,
    existing_by_root: dict[str, Problem],
) -> Problem:
    cfg, w = ctx.cfg, ctx.cfg.weights
    comp_ids = sorted({a.component_id for a in grp})
    earliest_by_comp: dict[str, datetime] = {}
    for a in grp:
        if a.component_id not in earliest_by_comp or a.started_at < earliest_by_comp[a.component_id]:
            earliest_by_comp[a.component_id] = a.started_at
    first_at = min(earliest_by_comp.values())

    candidates: list[Candidate] = []
    likely_change: str | None = None
    change_s = cfg.change_lookback_minutes * 60
    host_change_s = cfg.host_change_lookback_minutes * 60

    for cid in comp_ids:
        impacted = ctx.impacted(cid)
        fan_out = sum(1 for other in comp_ids if other != cid and other in impacted)
        reasons: list[str] = []
        if fan_out > 0:
            reasons.append("depends_on")
        score = fan_out * w.fan_out

        if earliest_by_comp[cid] == first_at:
            score += w.started_first
            reasons.append("started first")

        comp_ci = _snow_ci(cid, inventory)
        matched, chg_reasons = _match_changes_for_ci(
            comp_ci, changes, earliest_by_comp[cid], change_s
        )
        if matched is not None:
            score += len(chg_reasons) * w.servicenow_change
            reasons.extend(chg_reasons)
            if likely_change is None or matched.closed_at is None or matched.closed_at > earliest_by_comp[cid]:
                likely_change = matched.number

        if _rule_on(switches, "recent_change") and host_changes:
            for hc in host_changes:
                if hc.component == cid or hc.app == _app_of(cid):
                    diff = (earliest_by_comp[cid] - hc.at).total_seconds()
                    if 0 <= diff <= host_change_s:
                        score += w.host_file_change
                        reasons.append(f"host file change {hc.path} ({hc.change})")

        if _rule_on(switches, "vip_vs_local") and vip_local_stats:
            st_vl = vip_local_stats.get(cid)
            if st_vl and st_vl.get("vip_baseline_ms", 0) > 0 and st_vl.get("local_baseline_ms", 0) > 0:
                if (
                    st_vl["vip_p95_ms"] > cfg.vip_slow_factor * st_vl["vip_baseline_ms"]
                    and st_vl["local_p95_ms"] <= cfg.local_ok_factor * st_vl["local_baseline_ms"]
                ):
                    score += w.vip_vs_local
                    reasons.append("VIP slow while localhost probe normal (network/avi)")

        candidates.append(Candidate(component_id=cid, score=score, reasons=reasons or ["alert"]))

    # A silent server, VIP, NAS export or shared item that several alerting apps all sit on.
    suspect_layer: dict[str, Layer] = {}
    if ctx.dep_map is not None and _rule_on(switches, "shared_suspect"):
        dep_map = ctx.dep_map
        kinds = set(cfg.suspect_kinds)
        alerting_nodes = {ctx.node(c) for c in comp_ids}
        apps_behind: dict[str, set[str]] = {}
        for cid in comp_ids:
            for n in ctx.needs(cid):
                node = dep_map.nodes.get(n)
                if node is None or node.kind not in kinds or n in alerting_nodes:
                    continue
                apps_behind.setdefault(n, set()).add(_app_of(cid))
        for n, apps in apps_behind.items():
            if len(apps) < 2:
                continue
            users = dep_map.apps_using(n, through_apps=False) or apps
            share = min(1.0, len(apps) / len(users))
            node = dep_map.nodes[n]
            label = node.label if node.kind != "shared" else n
            candidates.append(Candidate(
                component_id=n,
                score=round(w.shared_suspect * len(apps) * share, 2),
                reasons=[
                    f"{len(apps)} alerting apps sit on {node.kind} {label} "
                    f"({len(apps)} of the {len(users)} apps that use it); no alert of its own"
                ],
            ))
            if node.kind == "shared":
                kind = inventory.shared[n.split("/", 1)[1]].kind if (inventory and n.split("/", 1)[1] in inventory.shared) else ""
                suspect_layer[n] = _SHARED_KIND_TO_LAYER.get(kind, "network")
            else:
                suspect_layer[n] = _NODE_KIND_TO_LAYER.get(node.kind, "host")

    candidates.sort(key=lambda c: (-c.score, earliest_by_comp.get(c.component_id, first_at), c.component_id))
    root = candidates[0].component_id

    affected_apps_set = {f"app:{_app_of(cid)}" for cid in comp_ids if not cid.startswith("shared/")}
    at_risk_ids = set(ctx.graph.impacted(root))
    if ctx.dep_map is not None:
        rn = ctx.node(root) or (root if root in ctx.dep_map.nodes else None)
        if rn:
            at_risk_ids |= {f"app:{a}" for a in ctx.dep_map.apps_using(rn)}
            # Apps that share a server, VIP or NAS export with the failing item are at risk too.
            for nb in ctx.dep_map.direct_needs(rn):
                node = ctx.dep_map.nodes.get(nb)
                if node is not None and node.kind in cfg.group_on_common:
                    at_risk_ids |= {f"app:{a}" for a in ctx.dep_map.apps_using(nb)}
    at_risk = sorted(
        x
        for x in at_risk_ids
        if x.startswith("app:")
        and x not in affected_apps_set
        and (switches is None or switches.is_on("app", x.split(":", 1)[1]))
        and (inventory is None or inventory.apps.get(x.split(":", 1)[1], None) is None or inventory.apps[x.split(":", 1)[1]].enabled)
    )

    if root in suspect_layer:
        layer: Layer = suspect_layer[root]
    elif root.startswith("shared/") and not likely_change:
        kind = inventory.shared[root[7:]].kind if (inventory and root[7:] in inventory.shared) else ""
        layer = _SHARED_KIND_TO_LAYER.get(kind, "network")
    else:
        comp_kind = inventory.components[root].kind if (inventory and root in inventory.components) else "app"
        has_vip_reason = any("VIP slow" in r for r in candidates[0].reasons)
        layer = "edge" if has_vip_reason else ("change" if likely_change else _KIND_TO_LAYER.get(comp_kind, "app"))

    prev = existing_by_root.get(root)
    return Problem(
        id=prev.id if prev else str(uuid.uuid4()),
        status="open",
        root=root,
        layer=layer,
        confidence=cfg.confidence_for(len(candidates[0].reasons)),
        candidates=candidates,
        affected_components=comp_ids,
        affected_apps=sorted(affected_apps_set),
        at_risk_apps=at_risk,
        started_at=min(a.started_at for a in grp),
        likely_change=likely_change,
        alerts=[a.id for a in grp],
        folded_alerts=len(grp),
        verdict=prev.verdict if prev else None,
    )
