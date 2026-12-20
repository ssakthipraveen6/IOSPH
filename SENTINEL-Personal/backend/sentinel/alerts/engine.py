from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any, Literal
import uuid

from sqlalchemy import Boolean, Text
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.alerts.notify import send as default_send
from sentinel.alerts.routing import recipients_for
from sentinel.alerts.rules import AlertRule
from sentinel.db import Base, UtcDateTime
from sentinel.maintenance import MaintenanceWindow, is_in_maintenance
from sentinel.stores.metrics import StoreUnavailable

logger = logging.getLogger(__name__)
UNKNOWN = object()


@dataclass
class Alert:
    """Firing or resolved alert instance."""

    id: str
    rule_id: str
    component_id: str
    started_at: datetime
    ended_at: datetime | None
    severity: Literal["warning", "critical"]
    last_value: float | None = None
    flapping: bool = False


@dataclass(frozen=True)
class DetectedItem:
    """Alertable item emitted by anomaly / SLO-burn / log detectors."""

    rule_id: str
    component_id: str
    severity: Literal["warning", "critical"]
    value: float | None
    message: str = ""
    notify: tuple[str, ...] = ()


class AlertRow(Base):
    """PostgreSQL storage for alert history."""

    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    component_id: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    last_value: Mapped[float | None] = mapped_column(nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    noise: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


@dataclass
class _RuleState:
    phase: Literal["ok", "pending", "firing", "resolving"] = "ok"
    pending_since: datetime | None = None
    resolving_since: datetime | None = None
    alert: Alert | None = None
    transitions: list[datetime] = None  # type: ignore[assignment]
    flapping_notified: bool = False

    def __post_init__(self):
        if self.transitions is None:
            self.transitions = []


def _compare(val: float, op: str, threshold: float) -> bool:
    if op == ">":
        return val > threshold
    if op == ">=":
        return val >= threshold
    if op == "<":
        return val < threshold
    return val <= threshold



def _breach(rule: AlertRule, samples: list) -> tuple[bool, float | None]:
    """A query without a top-level aggregation returns one series per node, controller or
    mirror, in no set order: the rule breaches when ANY series breaches (Prometheus
    semantics), and the value shown is the worst breaching one."""
    if not samples:
        return False, None
    breaching = [s.value for s in samples if _compare(s.value, rule.op, rule.threshold)]
    if breaching:
        worst = max(breaching) if rule.op in (">", ">=") else min(breaching)
        return True, worst
    return False, samples[0].value


class AlertEngine:
    """Evaluates alert rules every 60s with pending/resolving/flapping state machine."""

    def __init__(
        self,
        rules: list[AlertRule],
        metrics: Any,
        windows_fn: Callable[[datetime], list[MaintenanceWindow]] | None = None,
        send_fn: Callable[[Alert, list[str]], None] | None = None,
        resolving_s: int = 300,
        switches: Any = None,
    ) -> None:
        self.rules = rules
        self.metrics = metrics
        self._windows_fn = windows_fn or (lambda _now: [])
        self.settings: Any = None
        self.log_store: Any = None
        self._now: datetime | None = None
        self._send_fn = send_fn or (lambda alert, recips: default_send(alert, recips, settings=self.settings))
        self._resolving_s = resolving_s
        self.switches = switches
        self.inventory: Any = None
        self._states: dict[tuple[str, str], _RuleState] = {}
        self._detected_sources: dict[str, set[tuple[str, str]]] = {}
        self.last_unknown_count: int = 0
        self.last_all_held: bool = False

    def _rule_enabled(self, rule: AlertRule) -> bool:
        if self.switches is None:
            return True
        scope = rule.scope or {}
        for kind in ("app", "component", "group", "signal", "log_pattern", "check", "shared"):
            val = scope.get(kind)
            if val and not self.switches.is_on(kind, str(val)):
                return False
        return True

    def set_windows(self, windows_fn: Callable[[datetime], list[MaintenanceWindow]]) -> None:
        """Replace the maintenance-window source used to suppress paging."""
        self._windows_fn = windows_fn

    def firing_alerts(self) -> list[Alert]:
        return [
            st.alert
            for st in self._states.values()
            if st.phase in ("firing", "resolving") and st.alert is not None
        ]

    def _eval_rule_condition(self, rule: AlertRule, firing_rule_ids: set[str]) -> tuple[bool | object, float | None]:
        if rule.kind == "composite":
            ok = bool(rule.all_of) and all(rid in firing_rule_ids for rid in rule.all_of)
            return ok, 1.0 if ok else 0.0

        if rule.kind == "log":
            return self._eval_log_rule(rule)

        try:
            samples = self.metrics.instant(rule.query)
        except StoreUnavailable:
            return UNKNOWN, None

        if rule.kind == "absence":
            return (len(samples) == 0), None

        return _breach(rule, samples)

    def _eval_log_rule(self, rule: AlertRule) -> tuple[bool, float | None]:
        """Count log lines matching the rule's text in the last 5 minutes and compare with the threshold."""
        from datetime import timedelta

        from sentinel.stores.logs import LogQuery

        store = getattr(self, "log_store", None)
        now = getattr(self, "_now", None)
        if store is None or now is None:
            return False, None
        q = LogQuery(
            start=now - timedelta(minutes=5),
            end=now,
            app=rule.scope.get("app"),
            component=rule.scope.get("component"),
            min_level=rule.scope.get("level"),
            text=rule.query or None,
            limit=1000,
        )
        try:
            count = float(len(store.search(q)))
        except Exception:
            return False, None
        return _compare(count, rule.op, rule.threshold), count

    def tick(self, now: datetime) -> None:
        self._now = now
        windows = self._windows_fn(now)
        active_rules = [r for r in self.rules if self._rule_enabled(r)]
        non_composite = [r for r in active_rules if r.kind != "composite"]
        composite = [r for r in active_rules if r.kind == "composite"]

        metric_rules = 0
        unknown_count = 0
        for rule in non_composite:
            is_unknown = self._step_rule(rule, now, windows, set())
            if rule.kind != "log":
                metric_rules += 1
                if is_unknown:
                    unknown_count += 1

        self.last_unknown_count = unknown_count
        self.last_all_held = metric_rules > 0 and unknown_count == metric_rules
        if self.last_all_held:
            logger.warning("metrics store unavailable, alert states held (%d rules)", unknown_count)

        firing_ids = {a.rule_id for a in self.firing_alerts()}
        for rule in composite:
            self._step_rule(rule, now, windows, firing_ids)

    def _step_rule(
        self,
        rule: AlertRule,
        now: datetime,
        windows: list[MaintenanceWindow],
        firing_ids: set[str],
    ) -> bool:
        shared_id = rule.scope.get("shared")
        comp_id = rule.scope.get("component") or rule.scope.get("app") or (f"shared/{shared_id}" if shared_id else "global")
        if rule.kind in ("composite", "log", "absence"):
            cond, val = self._eval_rule_condition(rule, firing_ids)
            if cond is UNKNOWN:
                return True
            self._advance(rule, comp_id, cond, val, now, windows)
            return False
        try:
            samples = self.metrics.instant(rule.query)
        except StoreUnavailable:
            return True
        # Series from a component in another environment than its app (a staging URL polled by
        # the prod install, labelled sentinel_component) raise their own alert on that component,
        # so a staging controller that is down never pages as the prod app.
        groups: dict[str, list] = {comp_id: []}
        for smp in samples:
            groups.setdefault(self._alert_target(rule, smp, comp_id), []).append(smp)
        for rid, cid in list(self._states):
            if rid == rule.id:
                groups.setdefault(cid, [])  # no series this tick: let a firing alert resolve
        for cid, group in groups.items():
            cond, val = _breach(rule, group)
            self._advance(rule, cid, cond, val, now, windows)
        return False

    def _alert_target(self, rule: AlertRule, smp: Any, default: str) -> str:
        """The component a series alerts on: its own when it is in another env than its app."""
        if rule.scope.get("component") or self.inventory is None:
            return default
        sc = (getattr(smp, "labels", None) or {}).get("sentinel_component")
        if not sc:
            return default
        comp = getattr(self.inventory, "components", {}).get(sc)
        app = getattr(self.inventory, "apps", {}).get(sc.split("/", 1)[0])
        if comp is None or not comp.env:
            return default
        return sc if comp.env != (getattr(app, "env", None) if app is not None else None) else default

    def _advance(
        self,
        rule: AlertRule,
        comp_id: str,
        cond: bool | object,
        val: float | None,
        now: datetime,
        windows: list[MaintenanceWindow],
    ) -> None:
        st = self._states.setdefault((rule.id, comp_id), _RuleState())
        in_maint = is_in_maintenance(comp_id, windows)

        if st.phase == "ok":
            if cond:
                if rule.for_s <= 0:
                    self._fire(st, rule, comp_id, now, val, in_maint)
                else:
                    st.phase = "pending"
                    st.pending_since = now
        elif st.phase == "pending":
            if not cond:
                st.phase = "ok"
                st.pending_since = None
            elif st.pending_since and (now - st.pending_since).total_seconds() >= rule.for_s:
                self._fire(st, rule, comp_id, now, val, in_maint)
        elif st.phase == "firing":
            if st.alert:
                st.alert.last_value = val
            if not cond:
                st.phase = "resolving"
                st.resolving_since = now
        elif st.phase == "resolving":
            if cond:
                st.phase = "firing"
                st.resolving_since = None
            else:
                self._maybe_resolve(st, recipients_for(st.alert, rule, self.inventory) if st.alert else rule.notify, now, in_maint)

    def _maybe_resolve(
        self,
        st: _RuleState,
        notify: list[str],
        now: datetime,
        in_maint: bool,
    ) -> bool:
        quiet_needed = 1800 if (st.alert and st.alert.flapping) else self._resolving_s
        if st.resolving_since is None:
            st.phase = "resolving"
            st.resolving_since = now
        if (now - st.resolving_since).total_seconds() >= quiet_needed:
            if st.alert:
                st.alert.ended_at = now
                st.transitions.append(now)
                if not in_maint and not st.alert.flapping:
                    self._send_fn(st.alert, notify)
            st.phase = "ok"
            st.alert = None
            st.resolving_since = None
            return True
        return False

    def sync_detected(self, source: str, items: list[DetectedItem], now: datetime) -> None:
        """Open/refresh alerts for detected items and resolve those no longer active for ``source``."""
        windows = self._windows_fn(now)
        active_keys: set[tuple[str, str]] = set()
        for item in items:
            if self.switches is not None and not self.switches.is_on("component", item.component_id):
                continue
            key = (item.rule_id, item.component_id)
            active_keys.add(key)
            st = self._states.setdefault(key, _RuleState())
            in_maint = is_in_maintenance(item.component_id, windows)
            if st.phase in ("ok", "pending"):
                synthetic = AlertRule(
                    id=item.rule_id,
                    name=item.rule_id,
                    kind="threshold",
                    query="",
                    op=">",
                    threshold=0.0,
                    for_s=0,
                    severity=item.severity,
                    notify=list(item.notify),
                )
                self._fire(st, synthetic, item.component_id, now, item.value, in_maint)
            elif st.alert is not None:
                st.alert.last_value = item.value
                st.alert.severity = item.severity
                st.phase = "firing"
                st.resolving_since = None

        prev_keys = self._detected_sources.get(source, set())
        still_tracked: set[tuple[str, str]] = set(active_keys)
        for key in prev_keys - active_keys:
            st = self._states.get(key)
            if st is None or st.phase == "ok":
                continue
            _, comp_id = key
            in_maint = is_in_maintenance(comp_id, windows)
            if not self._maybe_resolve(st, [], now, in_maint):
                still_tracked.add(key)
        self._detected_sources[source] = still_tracked

    def _fire(
        self,
        st: _RuleState,
        rule: AlertRule,
        comp_id: str,
        now: datetime,
        val: float | None,
        in_maint: bool,
    ) -> None:
        cutoff = now - timedelta(hours=1)
        st.transitions = [t for t in st.transitions if t >= cutoff]
        st.transitions.append(now)
        is_flapping = len(st.transitions) >= 4

        alert = Alert(
            id=str(uuid.uuid4()),
            rule_id=rule.id,
            component_id=comp_id,
            started_at=now,
            ended_at=None,
            severity=rule.severity,
            last_value=val,
            flapping=is_flapping,
        )
        st.phase = "firing"
        st.pending_since = None
        st.alert = alert

        if not in_maint:
            recips = recipients_for(alert, rule, self.inventory)
            if is_flapping:
                if not st.flapping_notified:
                    st.flapping_notified = True
                    self._send_fn(alert, recips)
            else:
                self._send_fn(alert, recips)
