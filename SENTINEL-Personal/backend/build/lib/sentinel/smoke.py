from dataclasses import dataclass
import httpx


@dataclass
class SmokeCheck:
    name: str
    ok: bool
    detail: str


def run_smoke(base_url: str, http: httpx.Client) -> list[SmokeCheck]:
    """Run non-destructive post-deploy smoke checks against a live SENTINEL URL."""
    base = base_url.rstrip("/")
    checks: list[SmokeCheck] = []

    for name, path in [("livez", "/livez"), ("readyz", "/readyz"), ("ping", "/api/ping")]:
        try:
            r = http.get(f"{base}{path}")
            checks.append(SmokeCheck(name, r.status_code == 200, f"HTTP {r.status_code}"))
        except httpx.HTTPError as exc:
            checks.append(SmokeCheck(name, False, str(exc)))

    try:
        r = http.get(f"{base}/api/apps")
        checks.append(SmokeCheck("auth_enforced", r.status_code in (401, 403), f"HTTP {r.status_code}"))
    except httpx.HTTPError as exc:
        checks.append(SmokeCheck("auth_enforced", False, str(exc)))

    try:
        r = http.get(f"{base}/")
        checks.append(SmokeCheck("ui_root", r.status_code == 200, f"HTTP {r.status_code}"))
    except httpx.HTTPError as exc:
        checks.append(SmokeCheck("ui_root", False, str(exc)))

    return checks
