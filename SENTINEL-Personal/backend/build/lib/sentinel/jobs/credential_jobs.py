"""Daily credential and certificate expiry scan (``credential_expiry`` job).

For every ``credentials:`` entry in the app YAML files, one of four sources gives the expiry:

- ``tls``: TLS handshake on each ``tls_endpoints`` host:port (the served certificate);
- ``cyberark_file``: the certificate object itself, read from the app's own safe with CCP
  (PEM or base64 DER in the secret field). The content stays in memory only;
- ``cyberark``: the expiry property of the account in PVWA (read-only user, never retrieves);
- ``manual``: ``expires_at`` in the YAML.

Keys (``paired_with: <certificate id>``) show their certificate's expiry. Written series:
``sentinel_credential_days_left``, ``sentinel_credential_rotation_ok`` (PVWA only),
``sentinel_credential_expiry_unknown`` and ``sentinel_credential_mismatch`` (a certificate
kept in CyberArk differs from the one a server presents).
"""
from __future__ import annotations

from datetime import datetime
import logging
from typing import Any, Callable

from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)


def _days(not_after: datetime, now: datetime) -> int:
    return int((not_after - now).total_seconds() // 86400)


def _split_endpoint(ep: str) -> tuple[str, int]:
    """"host:port" or "host" (port 443)."""
    text = ep.strip()
    if text.count(":") == 1:
        host, port_str = text.split(":")
        if port_str.isdigit():
            return host, int(port_str)
        return host, 443
    return text, 443


def scan_credentials(
    inv: Any,
    now: datetime,
    *,
    expiry_property_default: str,
    fetch_object: Callable[[str, str], str] | None,
    tls_reader: Callable[[str, int], dict | None],
    pvwa: Any | None,
) -> list[Sample]:
    """Build the expiry samples for every credential in the inventory (no I/O of its own)."""
    from sentinel.secrets.cyberark_pvwa import parse_credential_expiry
    from sentinel.secrets.x509_dates import parse_certificates
    from sentinel.setup_check import is_placeholder

    samples: list[Sample] = []
    for app_id, app in sorted(inv.apps.items()):
        if not getattr(app, "enabled", True):
            continue
        creds = list(getattr(app, "credentials", None) or [])
        cert_days: dict[str, int] = {}
        # Certificates first, so keys that are paired with one can use its date.
        ordered = sorted(creds, key=lambda c: 1 if c.paired_with else 0)
        for cred in ordered:
            base = {
                "sentinel_app": app_id,
                "credential": cred.id,
                "kind": cred.kind,
                "safe": cred.safe,
                "source": cred.expires_from,
                "owner_group": cred.owner_group,
            }
            if cred.used_by:
                base["used_by"] = ",".join(cred.used_by)
            days: int | None = None
            rotation_ok: bool | None = None
            extra: list[Sample] = []

            if cred.paired_with and cred.kind != "certificate":
                base["paired_with"] = cred.paired_with
                days = cert_days.get(cred.paired_with)
            elif cred.expires_from == "manual":
                if cred.expires_at is not None:
                    exp = cred.expires_at if cred.expires_at.tzinfo else cred.expires_at.replace(tzinfo=now.tzinfo)
                    days = _days(exp, now)
            elif cred.expires_from == "tls":
                for ep in cred.tls_endpoints:
                    if not ep or is_placeholder(ep):
                        continue
                    host, port = _split_endpoint(ep)
                    info = tls_reader(host, port)
                    if info is None:
                        continue
                    d = _days(info["not_after"], now)  # type: ignore[arg-type]
                    labels = {**base, "endpoint": f"{host}:{port}", "fingerprint": str(info.get("sha1") or ""),
                              "subject": str(info.get("subject_cn") or "")}
                    extra.append(Sample(labels, float(d), now, "sentinel_credential_days_left"))
                    days = d if days is None else min(days, d)
            elif cred.expires_from == "cyberark_file" and cred.kind == "certificate":
                if fetch_object is not None and not is_placeholder(cred.safe) and not is_placeholder(cred.object):
                    try:
                        certs = parse_certificates(fetch_object(cred.safe, cred.object))
                    except Exception as exc:  # content is never logged, only the error type
                        logger.warning("credential %s/%s: CyberArk read failed (%s)", app_id, cred.id, type(exc).__name__)
                        certs = []
                    for c in certs:
                        pos = "leaf" if c["is_leaf"] else "chain"
                        d = _days(c["not_after"], now)  # type: ignore[arg-type]
                        labels = {**base, "chain_position": pos, "fingerprint": str(c["sha1"]),
                                  "subject": str(c["subject_cn"]), "serial": str(c["serial"])}
                        extra.append(Sample(labels, float(d), now, "sentinel_credential_days_left"))
                        if c["is_leaf"]:
                            days = d
                            # Same certificate served where it is used? A different one = renewed
                            # in the safe but not deployed (or the other way round).
                            for ep in cred.tls_endpoints:
                                if not ep or is_placeholder(ep):
                                    continue
                                host, port = _split_endpoint(ep)
                                served = tls_reader(host, port)
                                if served is None:
                                    continue
                                same = str(served.get("sha1")) == str(c["sha1"])
                                samples.append(Sample({**base, "endpoint": f"{host}:{port}"}, 0.0 if same else 1.0, now,
                                                      "sentinel_credential_mismatch"))
            elif cred.expires_from == "cyberark" and pvwa is not None and not is_placeholder(cred.object):
                try:
                    meta = pvwa.get_account_metadata(cred.safe, cred.object)
                except Exception as exc:
                    logger.warning("credential %s/%s: PVWA read failed (%s)", app_id, cred.id, type(exc).__name__)
                    meta = None
                if meta is not None:
                    prop = cred.expiry_property or expiry_property_default
                    d, rotation_ok = parse_credential_expiry(meta, "" if is_placeholder(prop) else prop, now=now)
                    days = d

            if days is not None and cred.kind == "certificate":
                cert_days[cred.id] = days
            if extra:
                samples.extend(extra)
            elif days is not None:
                samples.append(Sample(dict(base), float(days), now, "sentinel_credential_days_left"))
            if days is None:
                samples.append(Sample(dict(base), 1.0, now, "sentinel_credential_expiry_unknown"))
            if rotation_ok is not None:
                samples.append(Sample(dict(base), 1.0 if rotation_ok else 0.0, now, "sentinel_credential_rotation_ok"))
    return samples


def credential_expiry(ctx: Any) -> None:
    """Worker job: scan every credential once a day (02:30 UTC) and write the series."""
    from sentinel.collect.tls_cert import read_tls_cert_info
    from sentinel.secrets import fetch_object, get_secret
    from sentinel.secrets.cyberark_pvwa import CyberArkPvwaClient
    from sentinel.setup_check import is_placeholder

    if ctx.writer is None:
        return
    inv = ctx.inventory_store.current
    if not any(getattr(a, "credentials", None) for a in inv.apps.values()):
        return
    settings = ctx.settings
    pvwa = None
    pvwa_url = settings.cyberark_pvwa_url or ""
    needs_pvwa = any(c.expires_from == "cyberark" for a in inv.apps.values() for c in (a.credentials or []))
    try:
        if needs_pvwa and pvwa_url and not is_placeholder(pvwa_url):
            try:
                raw = get_secret(settings.cyberark_pvwa_secret)
                if ":" in raw:
                    user, pw = raw.split(":", 1)
                    pvwa = CyberArkPvwaClient(pvwa_url, user, pw, ca_bundle=settings.ca_bundle or True)
                    pvwa.logon()
            except Exception as exc:
                logger.warning("PVWA logon failed (%s); CyberArk expiry dates stay unknown", type(exc).__name__)
                pvwa = None
        samples = scan_credentials(
            inv,
            ctx.now,
            expiry_property_default=settings.cyberark_expiry_property,
            fetch_object=fetch_object,
            tls_reader=lambda h, p: read_tls_cert_info(h, p),
            pvwa=pvwa,
        )
    finally:
        if pvwa is not None:
            try:
                pvwa.__exit__(None, None, None)
            except Exception:
                pass
    if samples:
        ctx.writer.write(samples)
