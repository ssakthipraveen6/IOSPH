import json
from pathlib import Path
from typing import Any, Callable
import httpx

from sentinel.ai.redact import redact
from sentinel.inventory.models import AppFile
from sentinel.packs.base import resolve_url_and_auth

_REDACT_KEYS = {"licensekey", "key", "password", "token", "secret", "authorization", "cookie"}


def _scrub(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in _REDACT_KEYS:
                out[k] = "[REDACTED]"
            else:
                out[k] = _scrub(v)
        return out
    if isinstance(obj, list):
        return [_scrub(x) for x in obj]
    if isinstance(obj, str):
        return redact(obj)
    return obj


def capture_fixtures(
    app: AppFile,
    endpoints: list[str],
    out_dir: Path,
    http: httpx.Client,
    get_secret: Callable[[str], str],
) -> Path:
    """Capture and redact JSON responses from product endpoints into out_dir."""
    base_url, headers, auth = resolve_url_and_auth(app, get_secret)
    if not base_url:
        raise ValueError(f"App '{app.app}' has no url component with hosts")
    out_dir.mkdir(parents=True, exist_ok=True)
    routes: dict[str, Any] = {}
    for ep in endpoints:
        resp = http.get(f"{base_url}{ep}", headers=headers, auth=auth)
        try:
            routes[ep] = _scrub(resp.json())
        except Exception:
            routes[ep] = redact(resp.text)
    target = out_dir / "captured.json"
    target.write_text(json.dumps({"routes": routes}, indent=2), encoding="utf-8")
    return target
