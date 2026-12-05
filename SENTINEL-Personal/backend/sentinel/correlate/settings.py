"""Correlation tuning read from ``correlation.yaml`` next to the inventory.

Every value has a default equal to what SENTINEL used before the file existed, so an
install without the file behaves exactly as before. The file is reloaded with the
inventory (every 60 s); a file with errors is rejected and the last good values stay.
"""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

# Kinds of estate node that correlation can reason about (see sentinel/inventory/estate.py).
CommonKind = Literal["host", "avi", "nas", "shared"]


class CorrelationWeights(BaseModel):
    """Points added to a root-cause candidate for each piece of evidence."""

    model_config = {"extra": "forbid"}

    fan_out: float = Field(default=10.0, ge=0)  # per other alerting item that depends on it
    started_first: float = Field(default=2.0, ge=0)  # its alert started first in the problem
    servicenow_change: float = Field(default=5.0, ge=0)  # a ServiceNow change on its CI closed shortly before
    host_file_change: float = Field(default=4.0, ge=0)  # a watched file changed on one of its hosts
    vip_vs_local: float = Field(default=6.0, ge=0)  # VIP slow while the localhost probe is normal
    shared_suspect: float = Field(default=8.0, ge=0)  # per alerting app behind a silent shared item


class ConfidenceSettings(BaseModel):
    """confidence = base + per_reason x (number of reasons), capped at max."""

    model_config = {"extra": "forbid"}

    base: float = Field(default=0.5, ge=0, le=1)
    per_reason: float = Field(default=0.1, ge=0, le=1)
    max: float = Field(default=0.99, ge=0, le=1)
    shared_rule: float = Field(default=0.9, ge=0, le=1)  # LDAP / NAS / k8s volume rules


class CorrelationSettings(BaseModel):
    """Top-level schema of correlation.yaml."""

    model_config = {"extra": "forbid"}

    # Alerts on related items that start within this many minutes of each other form one problem.
    group_window_minutes: int = Field(default=15, ge=1, le=240)
    # A ServiceNow change that finished up to this long before an alert is a likely trigger.
    change_lookback_minutes: int = Field(default=120, ge=0, le=7 * 24 * 60)
    # A watched host file change up to this long before an alert is a likely trigger.
    host_change_lookback_minutes: int = Field(default=30, ge=0, le=7 * 24 * 60)
    # Shared LDAP / NAS rules need alerts on at least this many apps.
    shared_min_apps: int = Field(default=2, ge=1)
    # Alerts on two items that both sit on one node of these kinds are grouped, even when
    # neither depends on the other (two apps on one server, one Avi VS or one NAS export).
    group_on_common: list[CommonKind] = Field(default_factory=lambda: ["host", "avi", "nas"])
    # Node kinds offered as a "silent suspect" root when alerting apps all sit on it.
    suspect_kinds: list[CommonKind] = Field(default_factory=lambda: ["host", "avi", "nas", "shared"])
    # VIP-vs-localhost rule: VIP p95 above factor x baseline while local p95 within local factor.
    vip_slow_factor: float = Field(default=2.0, gt=1)
    local_ok_factor: float = Field(default=1.2, gt=1)
    # Discovered links not seen for this many days are dropped from the map.
    link_max_age_days: int = Field(default=7, ge=1, le=90)
    weights: CorrelationWeights = Field(default_factory=CorrelationWeights)
    confidence: ConfidenceSettings = Field(default_factory=ConfidenceSettings)

    def confidence_for(self, reasons: int) -> float:
        c = self.confidence
        return round(min(c.max, c.base + c.per_reason * reasons), 4)


def load_correlation_file(path: Path) -> CorrelationSettings:
    """Parse and validate correlation.yaml. Raises ValueError with a readable message."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, OSError) as exc:
        raise ValueError(str(exc)) from exc
    if not isinstance(raw, dict):
        raise ValueError("correlation.yaml must be a mapping")
    # Allow the settings either at the top level or under a "correlation:" key.
    body = raw.get("correlation", raw) if set(raw) <= {"correlation"} else raw
    return CorrelationSettings.model_validate(body or {})
