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
    return {"licences": licences, "certificates": certificates}


# Metrics that carry a certificate's days left, and where the certificate was seen.
_CERT_SOURCES = (
    ("url_cert_days_left", "url"),        # URL checks (fingerprint and subject from the TLS handshake)
    ("avi_cert_days_left", "avi"),        # Avi virtual service certificates
    ("cert_expiry_days", "host"),         # certificates reported per host (stg_demo, custom checks)
)


def _fingerprint(value: str | None) -> str:
    """Hex digits only ("SHA1 Fingerprint=AB:CD" and "abcd" are the same certificate)."""
    raw = (value or "").rsplit("=", 1)[-1].lower()
    return re.sub(r"[^0-9a-f]", "", raw)


def certificate_list(metrics: MetricsClient, scope) -> list[dict]:
    """Every certificate in scope once (same fingerprint = same certificate), soonest expiry first."""
    infos: list[CertInfo] = []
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
            else:
                host = lb.get("host") or lb.get("instance") or ""
                where = host
            fp = _fingerprint(lb.get("fingerprint"))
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
            "apps": c["apps"],
            "locations": c["locations"],
            "days_left": c["days_left"],
            "weak": c["weak"],
            "fingerprint": c["fingerprint"] if ":" not in c["fingerprint"] else "",
        })
    return out
