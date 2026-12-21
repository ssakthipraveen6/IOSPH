"""Optional Dynatrace problem feed (Problems API v2), read only.

GET <base>/api/v2/problems with problemSelector=status("open") and an optional extra selector
(e.g. managementZones("DevOps")); pages follow nextPageKey. Token scope: problems.read.
<base> is https://<env>.live.dynatrace.com (SaaS) or https://<host>/e/<environment-id> (Managed).
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from sentinel.secrets import get_secret as default_get_secret

MAX_PAGES = 20


@dataclass
class ExternalProblem:
    id: str
    title: str
    severity: str
    source: str = "From Dynatrace"
    display_id: str = ""
    impact: str = ""
    status: str = "OPEN"
    started_at: str | None = None
    zones: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    url: str = ""


def _ms_to_iso(ms: object) -> str | None:
    try:
        val = int(ms)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if val <= 0:
        return None
    return datetime.fromtimestamp(val / 1000.0, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class DynatraceConnector:
    """Optional Dynatrace problem feed; makes zero calls when disabled."""

    def __init__(
        self,
        base_url: str,
        token_secret: str,
        enabled: bool = False,
        http: httpx.Client | None = None,
        get_secret: Callable[[str], str] = default_get_secret,
        problem_selector: str = "",
        lookback: str = "now-30d",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token_secret = token_secret
        self.enabled = enabled
        from sentinel.net import make_client

        self._http = http or make_client(timeout=10.0)
        self._get_secret = get_secret
        self.problem_selector = problem_selector.strip()
        self.lookback = lookback

    def _problem(self, p: dict) -> ExternalProblem:
        pid = str(p.get("problemId", ""))
        return ExternalProblem(
            id=pid,
            title=str(p.get("title", "")),
            severity=str(p.get("severityLevel", "WARNING")),
            source="From Dynatrace",
            display_id=str(p.get("displayId") or ""),
            impact=str(p.get("impactLevel") or ""),
            status=str(p.get("status") or "OPEN"),
            started_at=_ms_to_iso(p.get("startTime")),
            zones=[str(z.get("name")) for z in p.get("managementZones") or [] if isinstance(z, dict) and z.get("name")],
            entities=[str(e.get("name")) for e in p.get("affectedEntities") or [] if isinstance(e, dict) and e.get("name")],
            url=f"{self.base_url}/#problems/problemdetails;pid={pid}" if pid else "",
        )

    def open_problems(self) -> list[ExternalProblem]:
        if not self.enabled:
            return []
        token = self._get_secret(self.token_secret)
        headers = {"Authorization": f"Api-Token {token}", "Accept": "application/json"}
        selector = 'status("open")' + (f",{self.problem_selector}" if self.problem_selector else "")
        params: dict[str, str] = {"problemSelector": selector, "from": self.lookback, "pageSize": "500"}
        out: list[ExternalProblem] = []
        for _ in range(MAX_PAGES):
            resp = self._http.get(f"{self.base_url}/api/v2/problems", params=params, headers=headers)
            resp.raise_for_status()
            body = resp.json()
            out.extend(self._problem(p) for p in body.get("problems", []) if isinstance(p, dict))
            nxt = body.get("nextPageKey")
            if not nxt:
                break
            # With nextPageKey every other query parameter must be left out.
            params = {"nextPageKey": str(nxt)}
        return out
