from datetime import datetime
from typing import Any

from sentinel.collect.writer import MetricWriter
from sentinel.health.default_rules import DEFAULT_RULES
from sentinel.health.rollup import ComponentState, SEVERITY_ORDER, Status
from sentinel.inventory.loader import Inventory
from sentinel.stores.metrics import MetricsClient, Sample, StoreUnavailable

STATUS_TO_CODE: dict[Status, float] = {
    "healthy": 0.0,
    "warning": 1.0,
    "critical": 2.0,
    "maintenance": 3.0,
    "no_data": 2.0,
    "disabled": 4.0,
}


def _query_by_component(metrics: MetricsClient, query: str) -> dict[str, Sample]:
    try:
        samples = metrics.instant(query)
    except StoreUnavailable:
        return {}
    out: dict[str, Sample] = {}
    for s in samples:
        cid = s.labels.get("sentinel_component")
        if cid:
            out[cid] = s
    return out


def evaluate(
    inventory: Inventory,
    metrics: MetricsClient,
    now: datetime,
    maintenance_components: set[str] | None = None,
    writer: MetricWriter | None = None,
    switches: Any = None,
) -> dict[str, ComponentState]:
    """Evaluate component health states using default rules and write sentinel_component_status."""
    maint = maintenance_components or set()
    if switches is None:
        from sentinel.switches import Switches

        switches = Switches({}, {}, inventory, now)

    metric_names = {rule.metric for rules in DEFAULT_RULES.values() for rule in rules}
    metric_names |= {"avi_pool_members_total", "avi_pool_members_up"}
    by_metric = {m: _query_by_component(metrics, m) for m in sorted(metric_names)}

    states: dict[str, ComponentState] = {}
    out_samples: list[Sample] = []

    for cid, comp in inventory.components.items():
        app_id = cid.split("/", 1)[0]
        if not switches.is_on("component", cid) or not comp.enabled:
            states[cid] = ComponentState(
                component_id=cid,
                status="disabled",
                last_seen=None,
                reason="Switched off",
            )
            out_samples.append(
                Sample(
                    labels={"sentinel_app": app_id, "sentinel_component": cid},
                    value=STATUS_TO_CODE["disabled"],
                    at=now,
                    name="sentinel_component_status",
                )
            )
            continue
        rules = DEFAULT_RULES.get(comp.kind, [])

        worst_status: Status = "healthy"
        worst_reason: str | None = None
        last_seen: datetime | None = None
        saw_any = False

        for rule in rules:
            sample = by_metric.get(rule.metric, {}).get(cid)
            if sample is None:
                continue
            saw_any = True
            last_seen = sample.at
            triggered = (
                sample.value > rule.threshold if rule.op == ">" else sample.value < rule.threshold
            )
            if triggered and SEVERITY_ORDER[rule.severity] > SEVERITY_ORDER[worst_status]:
                worst_status = rule.severity
                worst_reason = rule.reason

        # Special rule for avi_vs: pool members up < total -> warning
        if comp.kind == "avi_vs":
            up_s = by_metric.get("avi_pool_members_up", {}).get(cid)
            tot_s = by_metric.get("avi_pool_members_total", {}).get(cid)
            if up_s is not None and tot_s is not None:
                saw_any = True
                last_seen = up_s.at
                if up_s.value < tot_s.value and SEVERITY_ORDER["warning"] > SEVERITY_ORDER[worst_status]:
                    worst_status = "warning"
                    worst_reason = "Pool members degraded"

        if not saw_any:
            worst_status = "no_data"
            worst_reason = "No metrics received"

        if cid in maint and worst_status != "critical":
            worst_status = "maintenance"
            worst_reason = "In maintenance window"

        states[cid] = ComponentState(
            component_id=cid,
            status=worst_status,
            last_seen=last_seen,
            reason=worst_reason,
        )
        out_samples.append(
            Sample(
                labels={"sentinel_app": app_id, "sentinel_component": cid},
                value=STATUS_TO_CODE[worst_status],
                at=now,
                name="sentinel_component_status",
            )
        )

    if writer is not None and out_samples:
        writer.write(out_samples)

    return states
