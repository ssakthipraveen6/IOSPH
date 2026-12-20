"""Version, licence and member counts from API paths set in the app YAML (``endpoints:``)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from sentinel.inventory.models import AppFile, LicenceEndpoint, MembersEndpoint, NodeGroup
from sentinel.packs.base import LicenceInfo, Member, resolve_url_and_auth


class EndpointError(ValueError):
    """The configured path or field did not match the API response."""


def dig(data: Any, path: str) -> Any:
    """Follow a dotted path ("a.b.0.c") through dicts and lists."""
    if not path:
        return data
    cur = data
    for part in path.split("."):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError) as exc:
                raise EndpointError(f"'{part}' is not a valid index in '{path}'") from exc
        elif isinstance(cur, dict):
            if part not in cur:
                raise EndpointError(f"field '{part}' not found (path '{path}')")
            cur = cur[part]
        else:
            raise EndpointError(f"cannot read '{part}' from a {type(cur).__name__} (path '{path}')")
    return cur


def _get_json(app: AppFile, path: str, http: httpx.Client, get_secret: Callable[[str], str]) -> Any:
    base, headers, auth = resolve_url_and_auth(app, get_secret)
    if not base:
        raise EndpointError("the app has no url component")
    resp = http.get(f"{base}/{path.lstrip('/')}", headers=headers, auth=auth)
    resp.raise_for_status()
    return resp.json()


def _parse_date(value: Any, fmt: str | None) -> datetime:
    if isinstance(value, (int, float)):
        secs = value / 1000.0 if value > 10_000_000_000 else float(value)
        return datetime.fromtimestamp(secs, tz=timezone.utc)
    text = str(value).strip()
    if fmt:
        dt = datetime.strptime(text, fmt)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    from sentinel.timeutil import parse_date_lenient

    parsed = parse_date_lenient(text)
    if parsed is None:
        raise ValueError(f"unrecognised date {text!r}; set date_format in the app YAML")
    return parsed


def endpoint_version(app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str]:
    out: dict[str, str] = {}
    cache: dict[str, Any] = {}
    for key, ep in app.endpoints.version.items():
        if ep.path not in cache:
            cache[ep.path] = _get_json(app, ep.path, http, get_secret)
        out[key] = str(dig(cache[ep.path], ep.field))
    return out


def endpoint_licence(app: AppFile, ep: LicenceEndpoint, http: httpx.Client, get_secret: Callable[[str], str],
                     now: datetime | None = None) -> LicenceInfo:
    now = now or datetime.now(timezone.utc)
    if ep.expires_at is not None and not ep.path:
        from sentinel.setup_check import is_placeholder

        if is_placeholder(str(ep.expires_at)):
            raise EndpointError(f"manual licence date for '{app.app}' is still a placeholder")
        expires = _parse_date(ep.expires_at, ep.date_format)
        return LicenceInfo(
            product=ep.product or app.name,
            days_left=max(0, int((expires - now).total_seconds() // 86400)),
            seats_used=0,
            seats_total=0,
            expires_at=expires,
        )
    data = _get_json(app, ep.path, http, get_secret)
    expires = _parse_date(dig(data, ep.expires_field), ep.date_format)
    return LicenceInfo(
        product=ep.product or app.name,
        days_left=max(0, int((expires - now).total_seconds() // 86400)),
        seats_used=int(dig(data, ep.seats_used_field)) if ep.seats_used_field else 0,
        seats_total=int(dig(data, ep.seats_total_field)) if ep.seats_total_field else 0,
        expires_at=expires,
    )


def endpoint_members(app: AppFile, ep: MembersEndpoint, http: httpx.Client,
                     get_secret: Callable[[str], str]) -> list[Member]:
    items = dig(_get_json(app, ep.path, http, get_secret), ep.list_field)
    if not isinstance(items, list):
        raise EndpointError(f"'{ep.list_field or '(response)'}' is not a list")
    online = {v.lower() for v in ep.online_values}
    busy = {v.lower() for v in ep.busy_values}
    out: list[Member] = []
    for item in items:
        state_raw = str(dig(item, ep.state_field)).lower()
        state = "busy" if state_raw in busy else "online" if state_raw in online else "offline"
        out.append(Member(name=str(dig(item, ep.name_field)), state=state))  # type: ignore[arg-type]
    return out


def app_version(pack: Any, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str]:
    if app.endpoints.version:
        return endpoint_version(app, http, get_secret)
    return pack.version(app, http, get_secret) or {}


def app_licence(pack: Any, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
    if app.endpoints.licence is not None:
        return endpoint_licence(app, app.endpoints.licence, http, get_secret)
    return pack.licence(app, http, get_secret)


def app_counts(pack: Any, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int]:
    """Size counts from the app's API, such as repositories or projects ({} when the pack has none)."""
    fn = getattr(pack, "counts", None)
    return (fn(app, http, get_secret) or {}) if fn else {}


def group_members(pack: Any, app: AppFile, group: NodeGroup, http: httpx.Client,
                  get_secret: Callable[[str], str]) -> list[Member] | None:
    ep = app.endpoints.members.get(group.id)
    if ep is not None:
        return endpoint_members(app, ep, http, get_secret)
    fn = getattr(pack, "group_members", None)
    return fn(app, group, http, get_secret) if fn else None
