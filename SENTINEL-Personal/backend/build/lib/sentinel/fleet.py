"""Agent fleet health tracking."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Boolean, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.inventory.loader import Inventory
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

AgentState = Literal["reporting", "silent", "never_reported", "unknown_host"]


class AgentRow(Base):
    """Persisted fleet health state per host."""

    __tablename__ = "agents"

    host: Mapped[str] = mapped_column(Text, primary_key=True)
    app: Mapped[str | None] = mapped_column(Text, nullable=True)
    os: Mapped[str | None] = mapped_column(Text, nullable=True)
    region: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    agent_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    probe_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(Text, nullable=False, default="never_reported")
    version_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    config_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


@dataclass
class AgentStatus:
    host: str
    app: str | None
    os: str | None
    region: str | None
    last_seen: datetime | None
    agent_version: str | None
    config_hash: str | None
    probe_version: str | None
    state: AgentState
    version_drift: bool = False
    config_drift: bool = False


def load_pinned_agent_version() -> str | None:
    versions_path = Path(__file__).resolve().parents[2] / "deploy" / "versions.json"
    if not versions_path.is_file():
        return None
    try:
        data = json.loads(versions_path.read_text(encoding="utf-8"))
        pinned = data.get("otelcol_contrib") or data.get("otelcol")
        if isinstance(pinned, dict):
            pinned = pinned.get("version")
        return str(pinned).lstrip("v") if pinned else None
    except Exception:
        return None


def compute_fleet_states(
    inventory: Inventory,
    metrics: MetricsClient | None,
    now: datetime,
    switches: Any = None,
    pinned_agent_version: str | None = None,
    expected_hash_fn: Callable[[str], str | None] | None = None,
) -> list[AgentStatus]:
    """Compute fleet state for every expected host and any unknown reporting host."""
    expected_hosts: dict[str, tuple[str, str | None, str | None]] = {}
    for app_id, app in inventory.apps.items():
        if not app.enabled or (switches is not None and not switches.is_on("app", app_id)):
            continue
        for comp in app.components:
            if comp.kind != "server" or not comp.enabled:
                continue
            if switches is not None and not switches.is_on("component", f"{app_id}/{comp.id}"):
                continue
            for h in comp.hosts:
                expected_hosts[h] = (app_id, None, comp.region or app.region)
        for grp in app.node_groups:
            # Any listed hosts count, whatever the group's discovery (pack, k8s or hosts):
            # their agents report with this app's labels, so they are not "unknown host".
            if not grp.enabled or not grp.hosts:
                continue
            if switches is not None and not switches.is_on("group", f"{app_id}/{grp.id}"):
                continue
            for h in grp.hosts:
                expected_hosts[h] = (app_id, grp.os, grp.region or app.region)

    last_seen_map: dict[str, datetime] = {}
    agent_ver_map: dict[str, str] = {}
    cfg_hash_map: dict[str, str] = {}
    probe_ver_map: dict[str, str] = {}

    if metrics is not None:
        from sentinel.health.host_pct import HOST_METRICS
        from sentinel.stores.fanout import gather

        res = gather(
            {
                "last_seen": lambda: metrics.instant(f"max by (host_name) (timestamp({HOST_METRICS}))"),
                # Collector 0.160 via remote write: otelcol_process_uptime_seconds_total.
                "uptime": lambda: metrics.instant("otelcol_process_uptime_seconds_total or otelcol_process_uptime"),
                "probe": lambda: metrics.instant("sentinel_probe_up"),
            },
            timeout_s=15.0,
        )
        if not isinstance(res["last_seen"], StoreUnavailable):
            for s in res["last_seen"]:
                h = s.labels.get("host_name") or s.labels.get("host")
                if h:
                    ts = s.at
                    if s.value > 1e9:
                        try:
                            raw_ts = s.value / 1000.0 if s.value > 1e11 else s.value
                            ts = datetime.fromtimestamp(raw_ts, tz=timezone.utc)
                        except (OSError, OverflowError, ValueError):
                            ts = s.at
                    last_seen_map[h] = ts
        if not isinstance(res["uptime"], StoreUnavailable):
            for s in res["uptime"]:
                h = s.labels.get("host_name") or s.labels.get("host")
                if not h:
                    continue
                if s.labels.get("service_version"):
                    agent_ver_map[h] = s.labels["service_version"]
                if s.labels.get("sentinel_agent_config_hash"):
                    cfg_hash_map[h] = s.labels["sentinel_agent_config_hash"]
        if not isinstance(res["probe"], StoreUnavailable):
            for s in res["probe"]:
                h = s.labels.get("host_name") or s.labels.get("host")
                if h and s.labels.get("sentinel_probe_version"):
                    probe_ver_map[h] = s.labels["sentinel_probe_version"]

    cutoff = now - timedelta(minutes=5)
    all_hosts = set(expected_hosts.keys()) | set(last_seen_map.keys())
    out: list[AgentStatus] = []

    for h in sorted(all_hosts):
        in_inv = h in expected_hosts
        app_id, os_name, region = expected_hosts.get(h, (None, None, None))
        last_seen = last_seen_map.get(h)
        if not in_inv:
            state: AgentState = "unknown_host"
        elif last_seen is None:
            state = "never_reported"
        elif last_seen >= cutoff:
            state = "reporting"
        else:
            state = "silent"

        aver = agent_ver_map.get(h)
        chash = cfg_hash_map.get(h)
        pver = probe_ver_map.get(h)
        v_drift = bool(pinned_agent_version and aver and aver != pinned_agent_version)
        exp_hash = expected_hash_fn(h) if expected_hash_fn else None
        c_drift = bool(exp_hash and chash and chash != exp_hash)

        out.append(
            AgentStatus(
                host=h,
                app=app_id,
                os=os_name,
                region=region,
                last_seen=last_seen,
                agent_version=aver,
                config_hash=chash,
                probe_version=pver,
                state=state,
                version_drift=v_drift,
                config_drift=c_drift,
            )
        )
    return out


def upsert_fleet_rows(session: Session, rows: list[AgentStatus], now: datetime) -> None:
    existing = {r.host: r for r in session.scalars(select(AgentRow)).all()}
    for item in rows:
        row = existing.get(item.host)
        if row is None:
            session.add(
                AgentRow(
                    host=item.host,
                    app=item.app,
                    os=item.os,
                    region=item.region,
                    first_seen=item.last_seen,
                    last_seen=item.last_seen,
                    agent_version=item.agent_version,
                    config_hash=item.config_hash,
                    probe_version=item.probe_version,
                    state=item.state,
                    version_drift=item.version_drift,
                    config_drift=item.config_drift,
                )
            )
        else:
            row.app = item.app
            row.os = item.os
            row.region = item.region
            if item.last_seen is not None:
                if row.first_seen is None:
                    row.first_seen = item.last_seen
                row.last_seen = item.last_seen
            row.agent_version = item.agent_version
            row.config_hash = item.config_hash
            row.probe_version = item.probe_version
            row.state = item.state
            row.version_drift = item.version_drift
            row.config_drift = item.config_drift
    session.commit()
