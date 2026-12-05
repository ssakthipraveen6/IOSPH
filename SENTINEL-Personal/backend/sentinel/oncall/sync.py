"""Read the on-call rota workbook from the wiki (the same file people would upload).

The file has the template's columns (Date, Region, Primary, Secondary, Manager). The
result of the last run is kept in the ``settings`` table, section ``oncall_rota_sync``,
and shown on Alerts & On-Call.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import httpx
from sqlalchemy.orm import Session

from sentinel.config import Settings
from sentinel.net import make_client
from sentinel.oncall.rota import RotaError, import_rota, save_rota
from sentinel.settings_store import SettingRow

STATUS_SECTION = "oncall_rota_sync"
MAX_ROTA_BYTES = 2 * 1024 * 1024


class RotaSyncError(Exception):
    pass


def rota_format(url: str) -> str:
    path = url.split("?", 1)[0].lower()
    return "csv" if path.endswith(".csv") else "xlsx"


def fetch_rota(settings: Settings, get_secret: Callable[[str], str], http: httpx.Client | None = None) -> bytes:
    headers: dict[str, str] = {}
    auth: Any = None
    try:
        if settings.rota_auth == "bearer":
            headers["Authorization"] = f"Bearer {get_secret(settings.rota_token_secret)}"
        elif settings.rota_auth == "basic":
            auth = (get_secret(settings.rota_user_secret), get_secret(settings.rota_password_secret))
    except Exception as exc:
        raise RotaSyncError("the wiki credentials cannot be read from the vault") from exc
    client = http or make_client(settings, timeout=30.0)
    try:
        resp = client.get(settings.rota_url, headers=headers, auth=auth, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise RotaSyncError(f"the wiki cannot be reached ({type(exc).__name__})") from exc
    if resp.status_code in (401, 403):
        raise RotaSyncError(f"the wiki refused the credentials (HTTP {resp.status_code})")
    if resp.status_code != 200:
        raise RotaSyncError(f"the wiki answered HTTP {resp.status_code}")
    if "text/html" in resp.headers.get("content-type", ""):
        raise RotaSyncError("the wiki sent a web page, not the file (check the download URL and sign-in)")
    if len(resp.content) > MAX_ROTA_BYTES:
        raise RotaSyncError("the rota file is larger than 2 MB")
    return resp.content


def sync_rota(
    settings: Settings,
    session: Session,
    now: datetime,
    get_secret: Callable[[str], str],
    http: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch, parse and store the rota; returns and saves the run's status."""
    status: dict[str, Any] = {"at": now.isoformat(), "url": settings.rota_url, "ok": False, "saved": 0, "error": None}
    try:
        data = fetch_rota(settings, get_secret, http)
        shifts = import_rota(data, rota_format(settings.rota_url))  # type: ignore[arg-type]
        status["saved"] = save_rota(session, shifts)
        status["ok"] = True
    except (RotaSyncError, RotaError) as exc:
        status["error"] = str(exc)
    except Exception as exc:  # not a workbook / CSV
        status["error"] = f"the file cannot be read as {rota_format(settings.rota_url).upper()} ({type(exc).__name__})"
    row = session.get(SettingRow, STATUS_SECTION)
    if row is None:
        session.add(SettingRow(section=STATUS_SECTION, data=status))
    else:
        row.data = status
    session.commit()
    return status


def last_sync(session: Session) -> dict[str, Any] | None:
    row = session.get(SettingRow, STATUS_SECTION)
    return dict(row.data) if row is not None else None
