from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import os
import socket
import time
from typing import Any, Callable
import yaml

from sentinel.config import Settings
from sentinel.flows import Flow, all_flows
from sentinel.inventory.loader import Inventory
from sentinel.net import make_client
from sentinel.secrets import get_secret


@dataclass
class Check:
    """Result of a single doctor check."""

    flow: str
    ok: bool
    state: str
    detail: str
    ms: float


_INBOUND_PREFIXES = ("avi_vip→", "collectors→", "avi→gateway_syslog", "clickhouse_")


def _check_tcp(flow: Flow, connect: Callable[..., Any]) -> Check:
    t0 = time.perf_counter()
    if flow.dest_host.startswith("/"):
        # A libpq Unix socket folder (local installs only): there is no TCP port to try.
        sock_file = f"{flow.dest_host.rstrip('/')}/.s.PGSQL.{flow.dest_port}"
        ok = os.path.exists(sock_file)
        return Check(flow=flow.name, ok=ok, state="ok" if ok else "unreachable", detail=sock_file, ms=0.0)
    try:
        sock = connect((flow.dest_host, flow.dest_port), timeout=5)
        try:
            sock.close()
        except Exception:
            pass
        ms = (time.perf_counter() - t0) * 1000.0
        return Check(flow=flow.name, ok=True, state="ok", detail=f"{flow.dest_host}:{flow.dest_port}", ms=ms)
    except Exception as exc:
        ms = (time.perf_counter() - t0) * 1000.0
        return Check(
            flow=flow.name,
            ok=False,
            state="unreachable",
            detail=f"{flow.dest_host}:{flow.dest_port}: {exc}",
            ms=ms,
        )


def _check_secrets(settings: Settings) -> list[Check]:
    t0 = time.perf_counter()
    checks: list[Check] = []
    if not settings.secrets_file.exists():
        return [Check("secrets_file", False, "not_configured", f"Missing {settings.secrets_file}", 0.0)]

    refs = yaml.safe_load(settings.secrets_file.read_text(encoding="utf-8")) or {}
    for field_name in type(settings).model_fields:
        if field_name.endswith("_secret") and field_name != "session_secret":
            sec_name = getattr(settings, field_name)
            if isinstance(sec_name, str) and sec_name and sec_name not in refs:
                checks.append(
                    Check(
                        flow=f"secret:{sec_name}",
                        ok=False,
                        state="not_configured",
                        detail=f"not_configured: secret '{sec_name}' not in secrets.yaml",
                        ms=0.0,
                    )
                )

    for sec_name in refs:
        try:
            _ = get_secret(sec_name)
            checks.append(
                Check(
                    flow=f"secret:{sec_name}",
                    ok=True,
                    state="ok",
                    detail="fetched",
                    ms=(time.perf_counter() - t0) * 1000.0,
                )
            )
        except RuntimeError:
            checks.append(
                Check(
                    flow=f"secret:{sec_name}",
                    ok=True,
                    state="not_configured",
                    detail="secret provider not initialized",
                    ms=0.0,
                )
            )
        except Exception as exc:
            checks.append(
                Check(
                    flow=f"secret:{sec_name}",
                    ok=False,
                    state="error",
                    detail=f"failed to fetch '{sec_name}': {type(exc).__name__}",
                    ms=(time.perf_counter() - t0) * 1000.0,
                )
            )
    return checks


def _check_tls_certs(settings: Settings) -> Check:
    if not settings.tls_certfile or not settings.tls_keyfile:
        return Check("tls_cert", True, "not_configured", "TLS cert/key not set", 0.0)
    cert_p = Path(settings.tls_certfile)
    key_p = Path(settings.tls_keyfile)
    if not cert_p.is_file() or not key_p.is_file():
        return Check("tls_cert", False, "error", "TLS cert or key file unreadable", 0.0)
    try:
        from cryptography import x509

        cert = x509.load_pem_x509_certificate(cert_p.read_bytes())
        days = (cert.not_valid_after_utc - datetime.now(timezone.utc)).total_seconds() / 86400.0
        if days <= 14:
            return Check("tls_cert", False, "error", f"TLS cert expires in {days:.1f} days", 0.0)
        return Check("tls_cert", True, "ok", f"valid ({days:.0f} days left)", 0.0)
    except Exception as exc:
        return Check("tls_cert", False, "error", str(exc), 0.0)


def run(
    settings: Settings,
    inventory: Inventory,
    *,
    connect: Callable[..., Any] = socket.create_connection,
    client_factory: Callable[..., Any] = make_client,
) -> list[Check]:
    """Run all connectivity and integration health checks in parallel."""
    flows = [
        f
        for f in all_flows(settings, inventory)
        if not f.name.startswith(_INBOUND_PREFIXES) and f.protocol != "sqlite"
    ]
    if settings.database_url.startswith("sqlite"):
        flows = [f for f in flows if f.name != "api_worker→postgres"]

    results: list[Check] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_check_tcp, f, connect) for f in flows]
        for fut in futs:
            results.append(fut.result(timeout=5.0))

    # Optional integrations -> not_configured when unset
    if not settings.smtp_host and not settings.manager_emails:
        results.append(Check("smtp", True, "not_configured", "SMTP not configured", 0.0))
    if not settings.ai_base_url:
        results.append(Check("ai", True, "not_configured", "AI API not configured", 0.0))
    if not settings.nas_rest_url:
        results.append(Check("nas", True, "not_configured", "NAS REST not configured (shares with protocol: snmp still poll)", 0.0))

    results.extend(_check_secrets(settings))
    results.append(_check_tls_certs(settings))
    results.extend(_setup_gaps(settings))
    return results


def _setup_gaps(settings: Settings) -> list[Check]:
    """Every blank, placeholder and missing secret entry (same list as `sentinel setup-check`)."""
    from sentinel import setup_check

    try:
        gaps = setup_check.run(settings)
    except Exception as exc:
        return [Check("setup", False, "error", f"setup check failed: {exc}", 0.0)]
    return [
        Check(f"setup:{g.area}:{g.where}", g.area == "optional", "not_configured", g.what, 0.0)
        for g in gaps
    ]
