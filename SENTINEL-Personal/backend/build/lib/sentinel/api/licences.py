import json
import re
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.envscope import fact_in_scope, request_scopes, scoped_instant
from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.packs.facts import PackFactRow
from sentinel.stores.metrics import MetricsClient, StoreUnavailable
from sentinel.versions.drift import CertInfo, dedupe_certs

router = APIRouter(prefix="/api/licences", tags=["licences"])


@router.get("")
@cached_view(60.0)
def get_licences(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    return licence_data(request, session)


def licence_data(request: Request, session: Session) -> dict:
    """Licences (pack facts) and certificate expiry (metrics) in the request's scope.

    Also used by the "At risk" list (sentinel/api/risks.py)."""
    scope, everything = request_scopes(request)
    rows = [
        r for r in session.scalars(select(PackFactRow).where(PackFactRow.kind == "licence")).all()
        if fact_in_scope(r.app, r.key, scope, everything)
    ]
    licences = []
    for r in rows:
        try:
            detail = json.loads(r.detail_json or "{}")
        except json.JSONDecodeError:
            detail = {}
        try:
            days_left = int(r.value)
        except ValueError:
            days_left = None
        licences.append(
            {
                "app": r.app,
                "product": r.key,
                "days_left": days_left,
                "updated_at": r.updated_at.isoformat().replace("+00:00", "Z"),
                **detail,
            }
        )

    certificates = certificate_list(request.app.state.metrics, scope)
    credentials = credential_list(request.app.state.metrics, scope)
    return {"licences": licences, "certificates": certificates, "credentials": credentials}


def _by_key(metrics: MetricsClient, metric: str, scope, pick: str = "first") -> dict[tuple[str, str], tuple[dict, float]]:
    """(app, credential) -> (labels, value). pick: first | min (soonest endpoint) | max (any mismatch).

    For days left a certificate chain read from CyberArk has one sample per certificate: the
    leaf's sample wins (an intermediate expiring is shown on the certificates list)."""
    try:
        samples = scoped_instant(metrics, metric, scope)
    except StoreUnavailable:
        return {}
    out: dict[tuple[str, str], tuple[dict, float]] = {}
    for s in samples:
        key = (s.labels.get("sentinel_app") or "", s.labels.get("credential") or "")
        if not key[1]:
            continue
        if s.labels.get("chain_position") == "chain":
            continue
        value = float(s.value)
        have = out.get(key)
        if have is None or (pick == "min" and value < have[1]) or (pick == "max" and value > have[1]):
            out[key] = (s.labels, value)
    return out


def credential_list(metrics: MetricsClient, scope) -> list[dict]:
    """One row per credential from the inventory `credentials:` blocks (job credential_expiry).

    Rows with an unknown expiry are kept (days_left None) so a missing PVWA property or an
    unreadable object is visible instead of silently dropped. Soonest expiry first."""
    days = _by_key(metrics, "sentinel_credential_days_left", scope, "min")
    unknown = _by_key(metrics, "sentinel_credential_expiry_unknown", scope)
    rotation = _by_key(metrics, "sentinel_credential_rotation_ok", scope)
    mismatch = _by_key(metrics, "sentinel_credential_mismatch", scope, "max")
    rows: list[dict] = []
    for key in sorted(set(days) | set(unknown)):
        labels = (days.get(key) or unknown.get(key))[0]
        rot = rotation.get(key)
        mis = mismatch.get(key)
        rows.append({
            "app": key[0],
            "credential": key[1],
            "kind": labels.get("kind") or "",
            "source": labels.get("source") or "",
            "safe": labels.get("safe") or "",
            "owner_group": labels.get("owner_group") or "",
            "used_by": [a for a in (labels.get("used_by") or "").split(",") if a],
            "days_left": int(days[key][1]) if key in days else None,
            "expiry_unknown": bool(unknown[key][1]) if key in unknown else key not in days,
            "rotation_ok": (bool(rot[1]) if rot else None),
            "mismatch": (bool(mis[1]) if mis else False),
        })
    rows.sort(key=lambda r: (r["days_left"] is None, r["days_left"] if r["days_left"] is not None else 0, r["app"], r["credential"]))
    return rows


# Metrics that carry a certificate's days left, and where the certificate was seen.
_CERT_SOURCES = (
    ("url_cert_days_left", "url"),        # URL checks (fingerprint and subject from the TLS handshake)
    ("avi_cert_days_left", "avi"),        # Avi virtual service certificates
    ("cert_expiry_days", "host"),         # certificates reported per host (stg_demo, custom checks)
    ("sentinel_credential_days_left", "cyberark"),  # CyberArk PVWA / manual credential expiry
)


def _fingerprint(value: str | None) -> str:
    """Hex digits only ("SHA1 Fingerprint=AB:CD" and "abcd" are the same certificate)."""
    raw = (value or "").rsplit("=", 1)[-1].lower()
    return re.sub(r"[^0-9a-f]", "", raw)


def certificate_list(metrics: MetricsClient, scope) -> list[dict]:
    """Every certificate in scope once (same fingerprint = same certificate), soonest expiry first."""
    infos: list[CertInfo] = []
    used_by: dict[str, set[str]] = {}  # fingerprint -> other apps that break with it (credentials: used_by)
    for metric, source in _CERT_SOURCES:
        try:
            samples = scoped_instant(metrics, metric, scope)
        except StoreUnavailable:
            continue
        for s in samples:
            lb = s.labels
            if source == "url":
                url = lb.get("url") or ""
                host = urlparse(url).hostname or ""
                where = url or host
            elif source == "avi":
                host = ""
                where = f"Avi VS {lb.get('vs') or ''}".strip()
            elif source == "cyberark":
                # Only certificate objects are certificates; keys/passwords are on the credentials list.
                if (lb.get("kind") or "certificate") != "certificate":
                    continue
                # No "host" label on these series: an endpoint name is not an inventory host and
                # would push the series out of the request scope (sample_in_scope).
                host = (lb.get("endpoint") or "").rsplit(":", 1)[0]
                where = lb.get("endpoint") or f"CyberArk {lb.get('safe') or ''}/{lb.get('credential') or ''}"
            else:
                host = lb.get("host") or lb.get("instance") or ""
                where = host
            fp = _fingerprint(lb.get("fingerprint"))
            if fp and lb.get("used_by"):
                used_by.setdefault(fp, set()).update(a for a in lb["used_by"].split(",") if a)
            infos.append(CertInfo(
                fingerprint=fp or f"{source}:{where}",
                subject=lb.get("subject") or lb.get("cert") or "",
                days_left=float(s.value),
                location=where,
                sig_alg=lb.get("sig_alg") or "",
                tls_version="",
                app=lb.get("sentinel_app") or "",
                host=host,
            ))
    out = []
    for c in dedupe_certs(infos):
        out.append({
            "subject": c["subject"],
            "host": c["hosts"][0] if c["hosts"] else "",
            "app": c["apps"][0] if c["apps"] else "",
            "apps": sorted(set(c["apps"]) | used_by.get(c["fingerprint"], set())),
            "locations": c["locations"],
            "days_left": c["days_left"],
            "weak": c["weak"],
            "fingerprint": c["fingerprint"] if ":" not in c["fingerprint"] else "",
        })
    return out
