"""Unified signal catalogue for anomaly detection (Plan 17 Step 1 / A1)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from sentinel.inventory.anomaly_config import AnomalyConfig
from sentinel.inventory.loader import Inventory
from sentinel.packs.base import pack_for


@dataclass(frozen=True)
class SignalSpec:
    id: str
    family: Literal["slowness", "resource", "logs", "errors"]
    entity_kind: Literal["app", "component", "host", "url", "avi_vs", "db", "service", "process", "jvm"]
    expr: str | None
    entity_label: str
    app: str
    unit: str
    bad: Literal["up", "down", "both"]
    creep: bool = False
    limit: float | None = None


def catalogue(
    inv: Inventory,
    cfg: AnomalyConfig | None = None,
    switches: Any = None,
) -> list[SignalSpec]:
    """Build the active anomaly signal catalogue for all enabled apps in ``inv``."""
    conf = cfg or getattr(inv, "anomaly", None) or AnomalyConfig()
    out: list[SignalSpec] = []

    def _family_on(family: str) -> bool:
        if not getattr(conf.families, family, True):
            return False
        if switches is not None and not switches.is_on("collector", f"anomaly_{family}"):
            return False
        return True

    def _sig_on(app_id: str, sig_id: str) -> bool:
        if not conf.signal_enabled(app_id, sig_id):
            return False
        if switches is not None and not switches.is_on("signal", f"{app_id}/{sig_id}"):
            return False
        return True

    for app_id, app in inv.apps.items():
        if not app.enabled:
            continue
        if switches is not None and not switches.is_on("app", app_id):
            continue

        # 1. Pack signals
        if _family_on("slowness"):
            pack = pack_for(app.pack or app_id)
            for sig_name, expr in pack.signals(app).items():
                sid = f"pack.{sig_name}"
                if _sig_on(app_id, sid) and _sig_on(app_id, sig_name):
                    out.append(
                        SignalSpec(
                            id=sid,
                            family="slowness",
                            entity_kind="app",
                            expr=expr,
                            entity_label="sentinel_app",
                            app=app_id,
                            unit="",
                            bad="up",
                        )
                    )

        # 2. Host resource signals (one query per app, grouped by host_name)
        has_hosts = any(c.hosts for c in app.components if c.enabled)
        if has_hosts and _family_on("resource"):
            host_specs = [
                (
                    "host.cpu",
                    f'avg by (host_name) (system_cpu_utilization_ratio{{sentinel_app="{app_id}",state!="idle"}})',
                    "ratio",
                    True,
                    1.0,
                ),
                (
                    "host.mem",
                    f'max by (host_name) (system_memory_utilization_ratio{{sentinel_app="{app_id}",state="used"}})',
                    "ratio",
                    True,
                    1.0,
                ),
                (
                    "host.disk",
                    f'max by (host_name) (system_filesystem_utilization_ratio{{sentinel_app="{app_id}",mode!="ro",type!~"tmpfs|devtmpfs|squashfs|overlay|iso9660|udf"}})',
                    "ratio",
                    True,
                    1.0,
                ),
                (
                    "host.disk_busy",
                    f'sum by (host_name) (rate(system_disk_io_time_seconds_total{{sentinel_app="{app_id}"}}[5m]))',
                    "s/s",
                    False,
                    None,
                ),
                (
                    "host.net_errors",
                    f'sum by (host_name) (rate(system_network_errors_total{{sentinel_app="{app_id}"}}[5m]) + rate(system_network_dropped_total{{sentinel_app="{app_id}"}}[5m]))',
                    "err/s",
                    False,
                    None,
                ),
            ]
            for sid, expr, unit, is_creep, lim in host_specs:
                if _sig_on(app_id, sid):
                    out.append(
                        SignalSpec(
                            id=sid,
                            family="resource",
                            entity_kind="host",
                            expr=expr,
                            entity_label="host_name",
                            app=app_id,
                            unit=unit,
                            bad="up",
                            creep=is_creep,
                            limit=lim,
                        )
                    )

        # 3. URL slowness
        has_urls = any(c.kind == "url" and c.enabled for c in app.components)
        if has_urls and _family_on("slowness"):
            for sid, metric in (("url.total_time", "url_response_ms"), ("url.ttfb", "url_ttfb_ms")):
                if _sig_on(app_id, sid):
                    out.append(
                        SignalSpec(
                            id=sid,
                            family="slowness",
                            entity_kind="url",
                            expr=f'max by (sentinel_component) ({metric}{{sentinel_app="{app_id}"}})',
                            entity_label="sentinel_component",
                            app=app_id,
                            unit="ms",
                            bad="up",
                        )
                    )

        # 4. Avi VS slowness & errors
        has_avi = any(c.kind == "avi_vs" and c.enabled for c in app.components)
        if has_avi:
            if _family_on("slowness") and _sig_on(app_id, "avi.latency"):
                out.append(
                    SignalSpec(
                        id="avi.latency",
                        family="slowness",
                        entity_kind="avi_vs",
                        expr=f'max by (sentinel_component) (avi_vs_response_ms{{sentinel_app="{app_id}"}})',
                        entity_label="sentinel_component",
                        app=app_id,
                        unit="ms",
                        bad="up",
                    )
                )
            if _family_on("errors") and _sig_on(app_id, "avi.error_pct"):
                out.append(
                    SignalSpec(
                        id="avi.error_pct",
                        family="errors",
                        entity_kind="avi_vs",
                        expr=f'max by (sentinel_component) (avi_vs_error_pct{{sentinel_app="{app_id}"}})',
                        entity_label="sentinel_component",
                        app=app_id,
                        unit="%",
                        bad="up",
                    )
                )

        # 5. JVM signals (only when app.jvm.enabled)
        jvm_cfg = getattr(app, "jvm", None)
        if jvm_cfg is not None and jvm_cfg.enabled and _family_on("resource"):
            for sid, expr, unit, is_creep in (
                ("jvm.heap_after_gc", f'max by (sentinel_component) (jvm_memory_used_bytes{{sentinel_app="{app_id}",area="heap"}})', "bytes", True),
                ("jvm.gc_pct", f'max by (sentinel_component) (rate(jvm_gc_duration_seconds_sum{{sentinel_app="{app_id}"}}[5m]) * 100)', "%", False),
                ("jvm.threads", f'max by (sentinel_component) (jvm_threads_live{{sentinel_app="{app_id}"}})', "count", False),
            ):
                if _sig_on(app_id, sid):
                    out.append(
                        SignalSpec(
                            id=sid,
                            family="resource",
                            entity_kind="jvm",
                            expr=expr,
                            entity_label="sentinel_component",
                            app=app_id,
                            unit=unit,
                            bad="up",
                            creep=is_creep,
                        )
                    )

        # 6. ClickHouse log signals (evaluated by log_anomalies job)
        if _family_on("logs"):
            for sid, bad in (("logs.errors", "up"), ("logs.error_ratio", "up"), ("logs.volume", "down")):
                if _sig_on(app_id, sid):
                    out.append(
                        SignalSpec(
                            id=sid,
                            family="logs",
                            entity_kind="component",
                            expr=None,
                            entity_label="sentinel_component",
                            app=app_id,
                            unit="lines",
                            bad=bad,  # type: ignore[arg-type]
                        )
                    )

    return out
