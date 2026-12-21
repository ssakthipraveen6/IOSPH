"""Pydantic model and loader for optional ``inventory/anomaly.yaml``."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError


class SpikeSettings(BaseModel):
    z: float = Field(default=4.0, ge=1.0)
    windows: int = Field(default=3, ge=1)


class ColdStartSettings(BaseModel):
    hours: int = Field(default=24, ge=1)
    z: float = Field(default=5.0, ge=1.0)
    windows: int = Field(default=3, ge=1)


class CreepSettings(BaseModel):
    pct_per_day: float = Field(default=5.0, gt=0.0)
    min_days: int = Field(default=7, ge=2)


class SilenceSettings(BaseModel):
    pct_of_baseline: float = Field(default=20.0, gt=0.0, le=100.0)
    minutes: int = Field(default=15, ge=1)


class AgreementSettings(BaseModel):
    minutes: int = Field(default=10, ge=1)
    min_signals: int = Field(default=2, ge=2)


class AnomalyFamilies(BaseModel):
    slowness: bool = True
    resource: bool = True
    logs: bool = True
    errors: bool = True


class AnomalyOverride(BaseModel):
    app: str
    signal: str
    z: float | None = Field(default=None, ge=1.0)
    enabled: bool = True


class AnomalyConfig(BaseModel):
    spike: SpikeSettings = Field(default_factory=SpikeSettings)
    cold_start: ColdStartSettings = Field(default_factory=ColdStartSettings)
    creep: CreepSettings = Field(default_factory=CreepSettings)
    silence: SilenceSettings = Field(default_factory=SilenceSettings)
    agreement: AgreementSettings = Field(default_factory=AgreementSettings)
    families: AnomalyFamilies = Field(default_factory=AnomalyFamilies)
    alert_min_confidence: Literal["low", "medium", "high"] = "medium"
    overrides: list[AnomalyOverride] = Field(default_factory=list)

    def z_for(self, app: str, signal: str, default: float) -> float:
        for ov in self.overrides:
            if ov.app == app and ov.signal == signal and ov.z is not None:
                return ov.z
        return default

    def signal_enabled(self, app: str, signal: str) -> bool:
        for ov in self.overrides:
            if ov.app == app and ov.signal == signal and not ov.enabled:
                return False
        return True


def load_anomaly_file(path: Path) -> AnomalyConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in {path.name}: {exc}") from exc
    if raw is None:
        return AnomalyConfig()
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must contain a mapping")
    try:
        return AnomalyConfig.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"Invalid anomaly config in {path.name}: {exc}") from exc
