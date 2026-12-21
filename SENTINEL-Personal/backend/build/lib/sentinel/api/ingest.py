"""SBOM ingest endpoint (POST /api/ingest/sbom)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re

from fastapi import APIRouter, HTTPException, Request

from sentinel.secrets import get_secret

router = APIRouter(prefix="/api/ingest", tags=["ingest"])

_MAX_SBOM_BYTES = 10 * 1024 * 1024
_MAX_CONNECTIONS_BYTES = 256 * 1024
_HOST_SAFE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _valid_ingest_tokens(request: Request) -> set[str]:
    settings = request.app.state.settings
    tokens: set[str] = set()
    prod = getattr(settings, "environment", "staging") == "prod"
    for name in (settings.ingest_tokens or ["SENTINEL_INGEST_TOKEN"]):
        # Production: tokens come from CyberArk only. Staging may also use the environment.
        val = None if prod else os.environ.get(name)
        if not val:
            try:
                val = get_secret(name)
            except Exception:
                val = None
        if val:
            tokens.add(val)
    return tokens


def require_ingest_token(request: Request) -> None:
    """Accept only a valid ingest token (agents, probes and the rollout tools)."""
    import hmac

    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth.split(" ", 1)[1].strip()
    if not any(hmac.compare_digest(token, t) for t in _valid_ingest_tokens(request)):
        raise HTTPException(status_code=403, detail="Invalid ingest token")


@router.get("/fleet-state/{host}")
def fleet_state(host: str, request: Request) -> dict[str, str | None]:
    """State of one host for the rollout tools' "wait until reporting" step."""
    require_ingest_token(request)
    if not _HOST_SAFE.match(host):
        raise HTTPException(status_code=422, detail="Invalid host name")
    from datetime import datetime, timedelta, timezone

    from sentinel.stores.metrics import StoreUnavailable

    metrics = request.app.state.metrics
    try:
        samples = metrics.instant(f'max by (host_name) (timestamp(system_cpu_time_seconds_total{{host_name="{host}"}}))')
    except StoreUnavailable:
        return {"host": host, "state": "unknown", "last_seen": None}
    if not samples:
        return {"host": host, "state": "never_reported", "last_seen": None}
    last = datetime.fromtimestamp(samples[0].value, tz=timezone.utc)
    state = "reporting" if datetime.now(timezone.utc) - last <= timedelta(minutes=5) else "silent"
    return {"host": host, "state": state, "last_seen": last.isoformat()}


@router.post("/sbom")
async def ingest_sbom(request: Request) -> dict[str, str]:
    require_ingest_token(request)

    raw = await request.body()
    if len(raw) > _MAX_SBOM_BYTES:
        raise HTTPException(status_code=413, detail="SBOM exceeds 10 MB limit")

    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if not isinstance(doc, dict) or doc.get("bomFormat") != "CycloneDX" or not isinstance(doc.get("components"), list):
        raise HTTPException(status_code=422, detail="Expected CycloneDX JSON with components list")

    host = str(((doc.get("metadata") or {}).get("component") or {}).get("name") or "")
    if not host or not _HOST_SAFE.match(host):
        raise HTTPException(status_code=422, detail="Invalid or missing metadata.component.name")

    data_dir = getattr(request.app.state.settings, "data_dir", None) or Path("data")
    out_dir = Path(data_dir) / "sbom"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{host}.json"
    out_path.write_bytes(raw)

    from sentinel.versions.host_os import record_host_os, sbom_os

    os_info = sbom_os(doc)
    if os_info is not None:
        from datetime import datetime, timezone

        store = request.app.state.inventory_store
        inv = getattr(store, "everything", store.current)
        with request.app.state.session_factory() as s:
            record_host_os(s, host, os_info, inv, datetime.now(timezone.utc))
            s.commit()
    return {"status": "ok", "host": host}


@router.post("/connections")
async def ingest_connections(request: Request) -> dict[str, object]:
    """Established TCP connections of one host (sentinel-probe), stored as discovered links."""
    require_ingest_token(request)
    raw = await request.body()
    if len(raw) > _MAX_CONNECTIONS_BYTES:
        raise HTTPException(status_code=413, detail="Connections payload exceeds 256 KB")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")
    host = str((doc or {}).get("host") or "") if isinstance(doc, dict) else ""
    if not _HOST_SAFE.match(host) or not isinstance(doc.get("connections"), list):
        raise HTTPException(status_code=422, detail="Expected {host, connections: [...]}")

    from datetime import datetime, timezone

    from sentinel.inventory.connections import record_connections
    from sentinel.switches import switches_for_request

    if not switches_for_request(request).is_on("collector", "connections"):
        return {"status": "off", "host": host, "links": 0}
    inv = request.app.state.inventory_store.everything if hasattr(request.app.state.inventory_store, "everything") else request.app.state.inventory_store.current
    with request.app.state.session_factory() as s:
        n = record_connections(s, host, doc["connections"], inv, datetime.now(timezone.utc))
        s.commit()
    return {"status": "ok", "host": host, "links": n}
