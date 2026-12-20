from datetime import datetime
from typing import Any

from sentinel.collect.writer import MetricWriter
from sentinel.health.default_rules import DEFAULT_RULES
from sentinel.health.rollup import DOWN_KIND_CODE, DOWN_KIND_METRIC, ComponentState, SEVERITY_ORDER, Status
from sentinel.inventory.loader import Inventory
from sentinel.stores.metrics import MetricsClient, Sample, StoreUnavailable

STATUS_TO_CODE: dict[Status, float] = {
    "healthy": 0.0,
    "warning": 1.0,
    "critical": 2.0,
    "maintenance": 3.0,
    "no_data": 2.0,
    "stale": 2.0,
    "unreachable": 2.0,
    "disabled": 4.0,
}

# url_up_reason classes that mean SENTINEL could not connect at all (C2 "unreachable"), as
# opposed to the server answering with an error.
CONNECT_FAIL_REASONS = frozenset({"dns", "refused", "timeout", "tls", "breaker_open"})
STALE_LOOKBACK = "24h"


def _last_seen_ts(metrics: MetricsClient, metric_names: set[str]) -> dict[str, float]:
    """Unix time of each component's newest sample of any health metric in the last 24 h."""
    names = "|".join(sorted(metric_names))
    q = f'max by (sentinel_component) (tlast_over_time({{__name__=~"{names}"}}[{STALE_LOOKBACK}]))'
    try:
        samples = metrics.instant(q)
    except Exception:  # noqa: BLE001 - without it a component is "no data", never "healthy"
        return {}
    return {s.labels["sentinel_component"]: float(s.value) for s in samples if s.labels.get("sentinel_component")}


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
    freshness_s: float = 180.0,
) -> dict[str, ComponentState]:
    """Evaluate component health states using default rules and write sentinel_component_status
    (plus sentinel_component_down_kind for no data / stale / unreachable)."""
    maint = maintenance_components or set()
    if switches is None:
        from sentinel.switches import Switches

        switches = Switches({}, {}, inventory, now)

    metric_names = {rule.metric for rules in DEFAULT_RULES.values() for rule in rules}
    metric_names |= {"avi_pool_members_total", "avi_pool_members_up"}
    by_metric = {m: _query_by_component(metrics, m) for m in sorted(metric_names)}
    url_reasons: dict[str, str] = {}
    try:
        for smp in metrics.instant("url_up_reason"):
            cid = smp.labels.get("sentinel_component")
            if cid and smp.labels.get("reason"):
                url_reasons[cid] = smp.labels["reason"]
    except Exception:  # noqa: BLE001 - without reasons a failed URL stays "critical"
        pass
    last_ts: dict[str, float] | None = None  # asked once, only if a component has no fresh data

    states: dict[str, ComponentState] = {}
    out_samples: list[Sample] = []

    from sentinel.setup_check import is_unfilled

    for cid, comp in inventory.components.items():
        app_id = cid.split("/", 1)[0]
        # A component whose address is still FILL-... is not set up: it can never send data, so it
        # is left out like a switched-off one instead of turning its app red as "no data".
        unfilled = bool(comp.hosts) and all(is_unfilled(h) for h in comp.hosts)
        if not switches.is_on("component", cid) or not comp.enabled or unfilled:
            states[cid] = ComponentState(
                component_id=cid,
                status="disabled",
                last_seen=None,
                reason="Not filled in yet (FILL value in the app YAML)" if unfilled and comp.enabled else "Switched off",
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
            if last_ts is None:
                last_ts = _last_seen_ts(metrics, metric_names)
            ts = last_ts.get(cid)
            age = now.timestamp() - ts if ts else None
            if age is not None and freshness_s < age <= 86400:
                worst_status = "stale"
                worst_reason = f"Data stopped arriving {int(age // 60)} min ago"
                last_seen = datetime.fromtimestamp(ts, tz=now.tzinfo)
            else:
                worst_status = "no_data"
                worst_reason = "No metrics received"
        elif (comp.kind == "url" and worst_status == "critical" and worst_reason == "URL unreachable"
              and url_reasons.get(cid) in CONNECT_FAIL_REASONS):
            worst_status = "unreachable"
            worst_reason = f"Cannot connect ({url_reasons[cid]})"

        if cid in maint and worst_status not in ("critical", "unreachable"):
            worst_status = "maintenance"
            worst_reason = "In maintenance window"

        down_kind = worst_status if worst_status in DOWN_KIND_CODE else None
        states[cid] = ComponentState(
            component_id=cid,
            # stale / unreachable are down: reported as critical (code 2), with down_kind saying why.
            status="critical" if worst_status in ("stale", "unreachable") else worst_status,
            last_seen=last_seen,
            reason=worst_reason,
            down_kind=down_kind,
        )
        out_samples.append(
            Sample(
                labels={"sentinel_app": app_id, "sentinel_component": cid},
                value=STATUS_TO_CODE[worst_status],
                at=now,
                name="sentinel_component_status",
            )
        )
        out_samples.append(
            Sample(
                labels={"sentinel_app": app_id, "sentinel_component": cid},
                value=DOWN_KIND_CODE.get(worst_status, 0.0),
                at=now,
                name=DOWN_KIND_METRIC,
            )
        )

    if writer is not None and out_samples:
        writer.write(out_samples)

    return states
