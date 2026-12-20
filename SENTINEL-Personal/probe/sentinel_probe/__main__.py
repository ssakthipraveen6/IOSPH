"""Main entry point for sentinel-probe.

Commands:
  sentinel-probe [run] --config probe.json [--once]
      Run the host checks every interval_seconds.
  sentinel-probe launch-collector --config probe.json --otelcol PATH --collector-config FILE
      Fetch the ingest token (CyberArk CCP in production), then run the
      collector with the token in its environment only. Used as the service
      command for the collector so the token never touches disk.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import threading
import time
from typing import Any, Callable

from sentinel_probe import __version__
from sentinel_probe.checks.cert_store import check_cert_paths
from sentinel_probe.checks.connections import collect_connections
from sentinel_probe.checks.handles import check_handles
from sentinel_probe.checks.host_depth import check_boot_time, check_tcp_retrans
from sentinel_probe.checks.jenkins_agent import check_jenkins_agent_files
from sentinel_probe.checks.localhost import check_localhost
from sentinel_probe.checks.nas import check_nas
from sentinel_probe.checks.ntp import check_ntp
from sentinel_probe.checks.packages import build_cyclonedx_sbom, collect_packages, os_info
from sentinel_probe.checks.paths import check_path
from sentinel_probe.checks.services import check_services
from sentinel_probe.checks.tcp import check_tcp
from sentinel_probe.checks.watch import scan_watched_files
from sentinel_probe.config import ProbeConfig
from sentinel_probe.otlp import build_logs_payload, build_metrics_payload, post_json
from sentinel_probe.secrets import TokenUnavailable, ingest_token

logger = logging.getLogger("sentinel_probe")

# A check whose previous run is still stuck (for example a hung NAS mount) is
# skipped instead of piling up threads.
_RUNNING: dict[str, threading.Thread] = {}


def run_with_timeout(name: str, fn: Callable[[], list[dict[str, Any]]], timeout_s: float) -> list[dict[str, Any]]:
    prev = _RUNNING.get(name)
    if prev is not None and prev.is_alive():
        return [{"name": "sentinel_probe_check_timeout", "value": 1.0, "labels": {"check": name}}]
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["points"] = fn()
        except Exception as exc:  # a failing check never stops the others
            box["error"] = exc

    t = threading.Thread(target=target, name=f"check-{name}", daemon=True)
    _RUNNING[name] = t
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        logger.warning("check %s exceeded %.0fs", name, timeout_s)
        return [{"name": "sentinel_probe_check_timeout", "value": 1.0, "labels": {"check": name}}]
    if "error" in box:
        logger.warning("check %s failed: %s", name, box["error"])
        return [{"name": "sentinel_probe_check_error", "value": 1.0, "labels": {"check": name}}]
    return box.get("points", [])


def run_once(cfg: ProbeConfig) -> None:
    points: list[dict] = [{"name": "sentinel_probe_up", "value": 1.0, "labels": {}}]
    t = cfg.check_timeout_seconds
    if cfg.localhost_url:
        points.extend(run_with_timeout("localhost", lambda: check_localhost(cfg.localhost_url), t))
    if cfg.nas_paths:
        points.extend(run_with_timeout("nas", lambda: check_nas(cfg.nas_paths, write_dir=cfg.nas_write_dir, host=cfg.host), t))
    if cfg.dns_host:
        def _check_dns() -> list[dict[str, Any]]:
            t0 = time.perf_counter()
            socket.getaddrinfo(cfg.dns_host, None)
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return [{"name": "sentinel_probe_dns_ms", "value": ms, "labels": {"host": cfg.dns_host or ""}}]

        points.extend(run_with_timeout("dns", _check_dns, t))
    points.extend(run_with_timeout("ntp", lambda: check_ntp(cfg.ntp_server), t))
    points.extend(run_with_timeout("handles", check_handles, t))
    points.extend(run_with_timeout("tcp", check_tcp, t))
    points.extend(run_with_timeout("boot_time", check_boot_time, t))
    points.extend(run_with_timeout("tcp_retrans", check_tcp_retrans, t))
    if cfg.paths:
        def _check_paths() -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for p in cfg.paths:
                host = str(p.get("host") or "")
                port = int(p.get("port") or 0)
                if not host or port <= 0:
                    continue
                expect = str(p.get("expect") or "open")
                tls = bool(p.get("tls", False))
                res = check_path(host, port, expect=expect, tls=tls)
                pid = str(p.get("id") or f"{host}:{port}")
                lbl = {"path": pid, "from_host": cfg.host, "to": f"{host}:{port}", "expect": expect}
                out.append({"name": "probe_path_up", "value": 1.0 if res.get("ok") else 0.0, "labels": lbl})
                if res.get("dns_ms") is not None:
                    out.append({"name": "probe_path_dns_ms", "value": float(res["dns_ms"]), "labels": lbl})
                if res.get("connect_ms") is not None:
                    out.append({"name": "probe_path_connect_ms", "value": float(res["connect_ms"]), "labels": lbl})
                if res.get("tls_ms") is not None:
                    out.append({"name": "probe_path_tls_ms", "value": float(res["tls_ms"]), "labels": lbl})
                if res.get("cert_days_left") is not None:
                    out.append({"name": "probe_path_cert_days_left", "value": float(res["cert_days_left"]), "labels": lbl})
            return out

        points.extend(run_with_timeout("paths", _check_paths, t))
    if cfg.services:
        def _check_svcs() -> list[dict[str, Any]]:
            return [
                {"name": "probe_service_up", "value": float(r["up"]), "labels": {"service": str(r["service"]), "state": str(r["state"])}}
                for r in check_services(cfg.services)
            ]

        points.extend(run_with_timeout("services", _check_svcs, t))
    if cfg.cert_paths:
        def _check_certs() -> list[dict[str, Any]]:
            return [
                {"name": "probe_cert_days_left", "value": float(r["days_left"]), "labels": {"path": str(r["path"])}}
                for r in check_cert_paths(cfg.cert_paths)
            ]

        points.extend(run_with_timeout("cert_paths", _check_certs, t))
    if cfg.jenkins_agent_files:
        def _check_jk_agents() -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for r in check_jenkins_agent_files(cfg.jenkins_agent_files):
                out.append({
                    "name": "sentinel_probe_jenkins_agent_file_ok",
                    "value": float(r.get("file_ok", 0)),
                    "labels": {"path": str(r.get("path", "")), "controller_url": str(r.get("controller_url", "")), "agent": str(r.get("agent", ""))},
                })
            return out

        points.extend(run_with_timeout("jenkins_agent_files", _check_jk_agents, t))

    events: list[dict] = []
    if cfg.watch_paths:
        out = run_with_timeout("watch", lambda: scan_watched_files(cfg.watch_paths, Path(cfg.state_file)), max(t, 60.0))
        for item in out:
            if item.get("name") in ("sentinel_probe_check_timeout", "sentinel_probe_check_error"):
                points.append(item)
            else:
                events.append(item)

    post_json(
        f"{cfg.otlp_endpoint.rstrip('/')}/v1/metrics",
        build_metrics_payload(points, cfg.host, cfg.app, extra_resource={"sentinel.probe.version": __version__}),
    )
    if events:
        post_json(f"{cfg.otlp_endpoint.rstrip('/')}/v1/logs", build_logs_payload(events, cfg.host, cfg.app))


def _payload_changed(state_file: str, key: str, payload: Any) -> bool:
    """Return True if the SHA-256 of payload differs from the last recorded hash in state_file."""
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    path = Path(state_file)
    try:
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        state = {}
    if not isinstance(state, dict):
        state = {}
    if state.get(key) == digest:
        return False
    state[key] = digest
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass
    return True


def upload_sbom(cfg: ProbeConfig, token_fn: Callable[[ProbeConfig], str] = ingest_token, post: Callable[..., None] = post_json) -> bool:
    if not (cfg.packages and cfg.sbom_url):
        return False
    try:
        token = token_fn(cfg)
    except TokenUnavailable as exc:
        logger.warning("SBOM upload skipped: %s", exc)
        return False
    sbom = build_cyclonedx_sbom(cfg.host, collect_packages(), os_info())
    if cfg.state_file and not _payload_changed(cfg.state_file, "sbom_sha256", sbom):
        return False
    post(cfg.sbom_url, sbom, headers={"Authorization": f"Bearer {token}"}, timeout=60.0)
    return True


def upload_connections(
    cfg: ProbeConfig,
    token_fn: Callable[[ProbeConfig], str] = ingest_token,
    post: Callable[..., None] = post_json,
    collect: Callable[..., list[dict[str, Any]]] = collect_connections,
) -> bool:
    """Send this host's established connections for dependency discovery."""
    if not (cfg.connections and cfg.connections_url):
        return False
    try:
        token = token_fn(cfg)
    except TokenUnavailable as exc:
        logger.warning("Connections upload skipped: %s", exc)
        return False
    rows = collect(cfg.ignore_ports, cfg.ignore_ips)
    payload = {"host": cfg.host, "app": cfg.app, "connections": rows}
    if cfg.state_file and not _payload_changed(cfg.state_file, "connections_sha256", payload):
        return False
    post(cfg.connections_url, payload, headers={"Authorization": f"Bearer {token}"}, timeout=30.0)
    return True


def launch_collector(cfg: ProbeConfig, otelcol: str, collector_config: str, token_fn: Callable[[ProbeConfig], str] = ingest_token, popen=subprocess.Popen) -> int:
    token = token_fn(cfg)
    env = dict(os.environ)
    env["SENTINEL_INGEST_TOKEN"] = token
    proc = popen([otelcol, f"--config={collector_config}"], env=env)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return proc.wait()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="sentinel-probe")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "launch-collector"])
    parser.add_argument("--config", type=Path, default=Path("probe.json"))
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--otelcol", default="otelcol-contrib")
    parser.add_argument("--collector-config", default="collector.yaml")
    args = parser.parse_args(argv)

    cfg = ProbeConfig.from_file(args.config)
    if cfg is None:
        logger.warning("probe.json not found at %s; exiting cleanly", args.config)
        return 0

    if args.command == "launch-collector":
        return launch_collector(cfg, args.otelcol, args.collector_config)

    last_sbom = -1e12
    last_conn = -1e12
    while True:
        try:
            run_once(cfg)
        except Exception as exc:
            logger.warning("Probe tick error: %s", exc)
        if (time.monotonic() - last_sbom) >= max(300, cfg.packages_interval_seconds):
            try:
                upload_sbom(cfg)
                last_sbom = time.monotonic()
            except Exception as exc:
                logger.warning("SBOM upload failed: %s", exc)
        if (time.monotonic() - last_conn) >= max(60, cfg.connections_interval_seconds):
            try:
                upload_connections(cfg)
            except Exception as exc:
                logger.warning("Connections upload failed: %s", exc)
            last_conn = time.monotonic()
        if args.once:
            break
        time.sleep(max(10, cfg.interval_seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
