"""Read-only CyberArk PVWA REST client for credential metadata & expiry tracking.

Never calls the retrieve-password endpoint and never stores secret values.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from sentinel.timeutil import parse_date_lenient


def parse_credential_expiry(
    meta: dict[str, Any] | None,
    expiry_property: str,
    *,
    now: datetime | None = None,
) -> tuple[int | None, bool]:
    """Return (days_left_or_None, rotation_ok) from PVWA account metadata."""
    if not meta:
        return None, True
    sm = meta.get("secretManagement") or {}
    status = str(sm.get("status") or "").strip().lower()
    rotation_ok = status not in ("failure", "failed", "error")

    props = meta.get("platformAccountProperties") or {}
    raw_exp = props.get(expiry_property)
    if not raw_exp:
        return None, rotation_ok
    exp = parse_date_lenient(str(raw_exp))
    if exp is None:
        return None, rotation_ok
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    ref = now or datetime.now(timezone.utc)
    days_left = int((exp - ref).total_seconds() // 86400)
    return days_left, rotation_ok


class CyberArkPvwaClient:
    """Read-only PVWA client using Logon -> GET /Accounts -> Logoff (never retrieves secrets)."""

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        ca_bundle: str | bool = True,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._username = username
        self._password = password
        self._token: str | None = None
        if http is not None:
            self._http = http
            self._owns_http = False
        else:
            from sentinel.net import make_client

            self._http = make_client(verify=ca_bundle, timeout=15.0)
            self._owns_http = True

    def logon(self) -> None:
        resp = self._http.post(
            f"{self.base_url}/PasswordVault/API/Auth/CyberArk/Logon",
            json={"username": self._username, "password": self._password},
        )
        resp.raise_for_status()
        tok = resp.json() if resp.content else resp.text
        self._token = str(tok).strip().strip('"')

    def logoff(self) -> None:
        if not self._token:
            return
        try:
            self._http.post(
                f"{self.base_url}/PasswordVault/API/Auth/Logoff",
                headers={"Authorization": self._token},
            )
        except httpx.HTTPError:
            pass
        finally:
            self._token = None

    def get_account_metadata(self, safe: str, obj: str) -> dict[str, Any] | None:
        if not self._token:
            self.logon()
        resp = self._http.get(
            f"{self.base_url}/PasswordVault/API/Accounts",
            params={"filter": f"safeName eq {safe}", "search": obj},
            headers={"Authorization": self._token or ""},
        )
        resp.raise_for_status()
        items = (resp.json() or {}).get("value") or []
        for item in items:
            if str(item.get("name") or "") == obj:
                return {
                    "name": item.get("name"),
                    "safeName": item.get("safeName"),
                    "platformAccountProperties": item.get("platformAccountProperties") or {},
                    "secretManagement": item.get("secretManagement") or {},
                    "lastModifiedTime": item.get("lastModifiedTime"),
                }
        # "search" is a substring match: never fall back to another account's details.
        return None

    def __enter__(self) -> "CyberArkPvwaClient":
        self.logon()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.logoff()
        if self._owns_http:
            self._http.close()
