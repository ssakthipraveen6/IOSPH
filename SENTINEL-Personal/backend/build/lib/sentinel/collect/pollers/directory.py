"""LDAP and SSO shared-layer pollers."""
from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import datetime, timezone
import time
from typing import Any
import xml.etree.ElementTree as ET

from cryptography import x509
import httpx

from sentinel.inventory.shared import SharedItem
from sentinel.stores.metrics import Sample


def _default_conn_factory(host: str, port: int, bind_dn: str, bind_pw: str, use_ssl: bool) -> Any:
    import ldap3

    srv = ldap3.Server(host, port=port, use_ssl=use_ssl, get_info=ldap3.NONE)
    return ldap3.Connection(srv, user=bind_dn, password=bind_pw, auto_bind=False)


def check_ldap(
    item: SharedItem,
    host: str,
    port: int,
    bind_dn: str,
    bind_pw: str,
    base_dn: str,
    now: datetime,
    use_ssl: bool = True,
    conn_factory: Callable[..., Any] | None = None,
) -> list[Sample]:
    factory = conn_factory or _default_conn_factory
    labels = {"shared_id": item.id}
    try:
        t0 = time.monotonic()
        conn = factory(host, port, bind_dn, bind_pw, use_ssl)
        connect_ms = round((time.monotonic() - t0) * 1000.0, 2)

        t1 = time.monotonic()
        bound = conn.bind()
        bind_ms = round((time.monotonic() - t1) * 1000.0, 2)
        if not bound:
            desc = str((getattr(conn, "result", None) or {}).get("description", "auth_failed"))
            state = "auth_failed" if "invalidCredentials" in desc or "auth" in desc else "error"
            return [
                Sample(labels={**labels, "state": state}, value=0.0, at=now, name="sentinel_ldap_up", reason=desc),
                Sample(labels=dict(labels), value=connect_ms, at=now, name="sentinel_ldap_connect_ms"),
                Sample(labels=dict(labels), value=bind_ms, at=now, name="sentinel_ldap_bind_ms"),
            ]

        t2 = time.monotonic()
        conn.search(search_base=base_dn, search_filter="(objectClass=*)", search_scope="BASE")
        search_ms = round((time.monotonic() - t2) * 1000.0, 2)
        try:
            conn.unbind()
        except Exception:
            pass

        return [
            Sample(labels={**labels, "state": "ok"}, value=1.0, at=now, name="sentinel_ldap_up"),
            Sample(labels=dict(labels), value=connect_ms, at=now, name="sentinel_ldap_connect_ms"),
            Sample(labels=dict(labels), value=bind_ms, at=now, name="sentinel_ldap_bind_ms"),
            Sample(labels=dict(labels), value=search_ms, at=now, name="sentinel_ldap_search_ms"),
        ]
    except Exception as exc:
        return [Sample(labels={**labels, "state": "error"}, value=0.0, at=now, name="sentinel_ldap_up", reason=str(exc))]


def check_sso(
    item: SharedItem,
    metadata_url: str,
    http: httpx.Client,
    now: datetime,
) -> list[Sample]:
    labels = {"shared_id": item.id}
    try:
        t0 = time.monotonic()
        resp = http.get(metadata_url, timeout=10.0)
        ms = round((time.monotonic() - t0) * 1000.0, 2)
        resp.raise_for_status()

        root = ET.fromstring(resp.text)
        min_days: int | None = None
        for elem in root.iter():
            if elem.tag.endswith("X509Certificate") and elem.text:
                der = base64.b64decode("".join(elem.text.split()))
                cert = x509.load_der_x509_certificate(der)
                exp = cert.not_valid_after_utc if hasattr(cert, "not_valid_after_utc") else cert.not_valid_after.replace(tzinfo=timezone.utc)
                days = max(0, int((exp - now).total_seconds() // 86400))
                min_days = days if min_days is None else min(min_days, days)

        samples = [
            Sample(labels=dict(labels), value=1.0, at=now, name="sentinel_sso_up"),
            Sample(labels=dict(labels), value=ms, at=now, name="sentinel_sso_metadata_ms"),
        ]
        if min_days is not None:
            samples.append(Sample(labels=dict(labels), value=float(min_days), at=now, name="sentinel_sso_cert_days_left"))
        return samples
    except Exception as exc:
        return [Sample(labels=dict(labels), value=0.0, at=now, name="sentinel_sso_up", reason=str(exc))]


def check_oidc_token(
    item: SharedItem,
    token_url: str,
    client_id: str,
    client_secret: str,
    http: httpx.Client,
    now: datetime,
) -> list[Sample]:
    """Time a client-credentials token request. Only the timing and status are kept."""
    labels = {"shared_id": item.id}
    try:
        t0 = time.monotonic()
        resp = http.post(
            token_url,
            data={"grant_type": "client_credentials"},
            auth=(client_id, client_secret),
            timeout=10.0,
        )
        ms = round((time.monotonic() - t0) * 1000.0, 2)
        ok = resp.status_code == 200 and "access_token" in (resp.json() if resp.content else {})
        return [
            Sample(labels={**labels, "status": str(resp.status_code)}, value=1.0 if ok else 0.0, at=now,
                   name="sentinel_oidc_token_ok", reason=None if ok else f"HTTP {resp.status_code}"),
            Sample(labels=dict(labels), value=ms, at=now, name="sentinel_oidc_token_ms"),
        ]
    except Exception as exc:
        return [Sample(labels={**labels, "status": "error"}, value=0.0, at=now, name="sentinel_oidc_token_ok", reason=str(exc))]


def directory_alert_rules(shared: dict[str, SharedItem]) -> list[Any]:
    """Alert rules for the shared LDAP and SSO items that are in the inventory."""
    from sentinel.alerts.rules import AlertRule

    rules: list[Any] = []
    for sid, item in sorted(shared.items()):
        scope = {"shared": sid}
        if item.kind == "ldap":
            rules.append(AlertRule(
                id=f"shared_{sid}_ldap_down", name=f"{item.name}: LDAP not answering", kind="threshold",
                query=f'min(sentinel_ldap_up{{shared_id="{sid}"}})', op="<", threshold=1, for_s=120,
                severity="critical", scope=scope,
            ))
            rules.append(AlertRule(
                id=f"shared_{sid}_ldap_bind_slow", name=f"{item.name}: LDAP bind slow", kind="threshold",
                query=f'max(sentinel_ldap_bind_ms{{shared_id="{sid}"}})', op=">", threshold=1000, for_s=300,
                severity="warning", scope=scope,
            ))
        elif item.kind == "sso":
            rules.append(AlertRule(
                id=f"shared_{sid}_sso_down", name=f"{item.name}: SSO metadata not answering", kind="threshold",
                query=f'min(sentinel_sso_up{{shared_id="{sid}"}})', op="<", threshold=1, for_s=120,
                severity="critical", scope=scope,
            ))
            for sev, days in (("warning", 30), ("critical", 7)):
                rules.append(AlertRule(
                    id=f"shared_{sid}_saml_cert_{days}d", name=f"{item.name}: SAML signing certificate expires in under {days} days",
                    kind="threshold", query=f'min(sentinel_sso_cert_days_left{{shared_id="{sid}"}})', op="<",
                    threshold=days, for_s=0, severity=sev, scope=scope,  # type: ignore[arg-type]
                ))
            if item.oidc_token_url:
                rules.append(AlertRule(
                    id=f"shared_{sid}_oidc_token_failing", name=f"{item.name}: OIDC token requests failing", kind="threshold",
                    query=f'min(sentinel_oidc_token_ok{{shared_id="{sid}"}})', op="<", threshold=1, for_s=300,
                    severity="critical", scope=scope,
                ))
    return rules
