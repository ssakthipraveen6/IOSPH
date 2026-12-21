from datetime import datetime, timezone
import hashlib
import socket
import ssl
import time
from typing import Protocol
from urllib.parse import urlparse
import httpx

from sentinel.collect.pollers.breaker import BreakerOpen, CircuitBreaker
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import Component
from sentinel.stores.metrics import Sample

__all__ = [
    "BreakerOpen",
    "BreakerRegistry",
    "CircuitBreaker",
    "RealTransportProbe",
    "TransportProbe",
    "check_url",
]


class TransportProbe(Protocol):
    """Measures DNS, TCP, TLS timings and TLS certificate days left."""

    def measure(
        self,
        target: str,
        now: datetime,
        ssl_context: ssl.SSLContext | None = None,
    ) -> tuple[dict[str, float], float | None]: ...


class RealTransportProbe:
    """Real socket/SSL transport probe.

    After an https measure, ``last_cert`` holds the server certificate's SHA-1 fingerprint
    and subject CN (used to list each certificate once on Certificates & licences).
    """

    last_cert: dict[str, str] | None = None

    def measure(
        self,
        target: str,
        now: datetime,
        ssl_context: ssl.SSLContext | None = None,
    ) -> tuple[dict[str, float], float | None]:
        parsed = urlparse(target)
        host = parsed.hostname
        if not host:
            return {}, None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        timings: dict[str, float] = {}
        t_dns = time.perf_counter()
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        timings["url_dns_ms"] = (time.perf_counter() - t_dns) * 1000.0
        if not infos:
            return timings, None

        t_tcp = time.perf_counter()
        sock = socket.create_connection((host, port), timeout=5.0)
        timings["url_tcp_ms"] = (time.perf_counter() - t_tcp) * 1000.0

        cert_days: float | None = None
        self.last_cert = None
        if parsed.scheme == "https":
            ctx = ssl_context or ssl.create_default_context()
            t_tls = time.perf_counter()
            try:
                with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                    timings["url_tls_ms"] = (time.perf_counter() - t_tls) * 1000.0
                    cert = ssock.getpeercert()
                    der = ssock.getpeercert(binary_form=True)
                    if der:
                        subject = dict(x[0] for x in (cert or {}).get("subject", ()) if x)
                        self.last_cert = {
                            "fingerprint": hashlib.sha1(der).hexdigest(),  # noqa: S324 - an identifier, not security
                            "subject": str(subject.get("commonName") or ""),
                        }
                    if cert and "notAfter" in cert:
                        expiry = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(
                            tzinfo=timezone.utc
                        )
                        cert_days = (expiry - now).total_seconds() / 86400.0
            except Exception:
                try:
                    sock.close()
                except Exception:
                    pass
                raise
        else:
            sock.close()
        return timings, cert_days


class _TargetFailure(Exception):
    """Internal wrapper so a failed check records a breaker failure while returning samples."""

    def __init__(self, samples: list[Sample]) -> None:
        super().__init__("target_failure")
        self.samples = samples


def _probe_once(
    component: Component,
    http: httpx.Client,
    now: datetime,
    target: str,
    ssl_context: ssl.SSLContext | None,
    transport_probe: TransportProbe,
) -> list[Sample]:
    labels = {"sentinel_component": component.id, "url": target}
    timings: dict[str, float] = {}
    cert_days: float | None = None

    if target.startswith(("http://", "https://")):
        try:
            timings, cert_days = transport_probe.measure(target, now, ssl_context)
        except ssl.SSLError as exc:
            raise _TargetFailure(
                [
                    Sample(
                        labels=dict(labels),
                        value=0.0,
                        at=now,
                        name="url_up",
                        reason=f"tls_error: {str(exc)[:120]}",
                    )
                ]
            ) from exc
        except OSError as exc:
            raise _TargetFailure(
                [Sample(labels=dict(labels), value=0.0, at=now, name="url_up", reason=str(exc))]
            ) from exc

    t0 = time.perf_counter()
    try:
        resp = http.get(target)
    except httpx.HTTPError as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        msg = str(exc)
        reason = f"tls_error: {msg[:120]}" if ("SSL" in msg.upper() or "CERTIFICATE" in msg.upper()) else msg
        raise _TargetFailure(
            [
                Sample(labels=dict(labels), value=0.0, at=now, name="url_up", reason=reason),
                Sample(labels=dict(labels), value=elapsed_ms, at=now, name="url_response_ms"),
            ]
        ) from exc

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if resp.status_code in (401, 403) and (
        component.expect_status is None or resp.status_code not in component.expect_status
    ):
        return [
            Sample(
                labels=dict(labels),
                value=float(resp.status_code),
                at=now,
                name="url_status_code",
                reason="auth_failed",
            )
        ]

    if component.expect_status is not None:
        up = 1.0 if resp.status_code in component.expect_status else 0.0
    else:
        up = 1.0 if 200 <= resp.status_code <= 399 else 0.0

    samples = [
        Sample(labels=dict(labels), value=up, at=now, name="url_up"),
        Sample(labels=dict(labels), value=elapsed_ms, at=now, name="url_response_ms"),
        Sample(labels=dict(labels), value=float(resp.status_code), at=now, name="url_status_code"),
        Sample(labels=dict(labels), value=elapsed_ms, at=now, name="url_ttfb_ms"),
    ]
    for metric_name, val in timings.items():
        samples.append(Sample(labels=dict(labels), value=val, at=now, name=metric_name))

    if cert_days is not None:
        cert_info = getattr(transport_probe, "last_cert", None) or {}
        cert_labels = {**labels, **{k: v for k, v in cert_info.items() if v}}
        samples.append(Sample(labels=cert_labels, value=cert_days, at=now, name="url_cert_days_left"))

    if up == 0.0:
        raise _TargetFailure(samples)
    return samples


def check_url(
    component: Component,
    http: httpx.Client,
    now: datetime,
    ssl_context: ssl.SSLContext | None = None,
    breakers: BreakerRegistry | None = None,
    transport_probe: TransportProbe | None = None,
) -> list[Sample]:
    """Check URL availability, latency timings, status code, and TLS cert days left."""
    target = component.hosts[0] if component.hosts else component.name
    if not target.startswith(("http://", "https://")):
        return [
            Sample(
                labels={"sentinel_component": component.id, "url": target},
                value=0.0,
                at=now,
                name="url_up",
                reason="invalid_url",
            )
        ]

    probe = transport_probe or RealTransportProbe()
    if breakers is None:
        try:
            return _probe_once(component, http, now, target, ssl_context, probe)
        except _TargetFailure as err:
            return err.samples

    try:
        return breakers.run(
            "url",
            target,
            component,
            now,
            lambda: _probe_once(component, http, now, target, ssl_context, probe),
        )
    except _TargetFailure as err:
        return err.samples
