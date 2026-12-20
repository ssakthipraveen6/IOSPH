from collections.abc import Callable
from datetime import datetime
import re
import time
import httpx

from sentinel.collect.pollers.breaker import retry_delay_with_jitter
from sentinel.itsm.models import Change, Incident, IncidentDraft, RequestItem, parse_snow_dt

_SYS_ID_RE = re.compile(r"^[0-9a-f]{32}$", re.IGNORECASE)
_CI_CACHE_TTL_S = 3600.0


def is_sys_id(value: str) -> bool:
    """True when ``value`` is a 32-character hex ServiceNow sys_id."""
    return bool(_SYS_ID_RE.fullmatch(value.strip()))


def _ci_clause(ci_values: list[str]) -> str:
    """Build an encoded query matching both sys_ids (cmdb_ciIN...) and names (cmdb_ci.nameIN...)."""
    sys_ids = [v for v in ci_values if is_sys_id(v)]
    names = [v for v in ci_values if not is_sys_id(v)]
    parts: list[str] = []
    if sys_ids:
        parts.append(f"cmdb_ciIN{','.join(sys_ids)}")
    if names:
        parts.append(f"cmdb_ci.nameIN{','.join(names)}")
    return "^NQ".join(parts)


def _ref_value(val: object) -> str:
    """A reference field as its sys_id: plain text with sysparm_exclude_reference_link,
    or ``{"value": ...}`` when a mock or older instance sends the long form."""
    if isinstance(val, dict):
        return str(val.get("value") or "")
    return str(val or "")


class ItsmUnavailable(RuntimeError):
    """Raised when ServiceNow fails after retries."""


class ServiceNow:
    """ServiceNow Table API client with paging and exponential backoff retries."""

    def __init__(
        self,
        base_url: str,
        user: str,
        password: str,
        http: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        from sentinel.net import make_client

        self._owns_http = http is None
        self._http = http or make_client(auth=(user, password), timeout=15.0)
        self._sleep = sleep_fn or time.sleep
        self._ci_cache: dict[str, tuple[str, float]] = {}

    def close(self) -> None:
        """Close the HTTP client this object opened (one passed in is left to its owner)."""
        if self._owns_http:
            self._http.close()

    def _request(self, method: str, path: str, **kwargs) -> dict:
        retries = 3  # waits about 2, 4 and 8 s (plus or minus 20 %) between tries
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self._http.request(method, f"{self.base_url}{path}", **kwargs)
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_err = ItsmUnavailable(f"ServiceNow HTTP {resp.status_code}")
                else:
                    resp.raise_for_status()
                    return resp.json() if resp.content else {}
            except httpx.HTTPError as exc:
                last_err = exc
            if attempt < retries:
                self._sleep(retry_delay_with_jitter(attempt, base_s=2.0, max_s=8.0))
        raise ItsmUnavailable(str(last_err))

    def _paged(self, table: str, query: str, fields: str | None = None) -> list[dict]:
        items: list[dict] = []
        offset = 0
        limit = 100
        while True:
            params = {
                "sysparm_query": query,
                "sysparm_limit": str(limit),
                "sysparm_offset": str(offset),
                # Reference fields (cmdb_ci) come back as the plain sys_id, not {link, value}.
                "sysparm_exclude_reference_link": "true",
            }
            if fields:
                params["sysparm_fields"] = fields
            data = self._request("GET", f"/api/now/table/{table}", params=params)
            page = data.get("result", [])
            items.extend(page)
            if len(page) < limit:
                break
            offset += limit
        return items

    def _resolve_ci_sys_id(self, name: str) -> str:
        """Resolve a CI name to its sys_id (cached for 1 hour); falls back to ``name`` if not found."""
        if not name or is_sys_id(name):
            return name
        now = time.monotonic()
        cached = self._ci_cache.get(name)
        if cached and (now - cached[1]) < _CI_CACHE_TTL_S:
            return cached[0]
        rows = self._request(
            "GET",
            "/api/now/table/cmdb_ci",
            params={"sysparm_query": f"name={name}", "sysparm_fields": "sys_id", "sysparm_limit": "1"},
        ).get("result", [])
        sys_id = str(rows[0].get("sys_id") or "") if rows else ""
        if sys_id:
            self._ci_cache[name] = (sys_id, now)
            return sys_id
        return name

    def changes(self, ci_ids: list[str], start: datetime, end: datetime) -> list[Change]:
        ci_q = _ci_clause(ci_ids)
        since = f"sys_updated_on>={_snow_date(start)}"
        if ci_q and "^NQ" in ci_q:
            q = "^NQ".join(f"{part}^{since}" for part in ci_q.split("^NQ"))
        elif ci_q:
            q = f"{ci_q}^{since}"
        else:
            q = since
        requested = set(ci_ids)
        fields = "number,cmdb_ci,cmdb_ci.name,short_description,state,start_date,end_date,work_start,work_end,closed_at"
        return [
            Change(
                number=r["number"],
                ci=_row_ci(r, requested),
                short_description=str(r.get("short_description", "")),
                state=str(r.get("state", "")),
                planned_start=parse_snow_dt(r.get("start_date")),
                planned_end=parse_snow_dt(r.get("end_date")),
                actual_start=parse_snow_dt(r.get("work_start")),
                actual_end=parse_snow_dt(r.get("work_end")),
                closed_at=parse_snow_dt(r.get("closed_at")),
            )
            for r in self._paged("change_request", q, fields=fields)
        ]

    def incidents(self, ci_ids: list[str], start: datetime, end: datetime) -> list[Incident]:
        """Incidents on these CIs opened between start and end (UTC; the integration user's
        time zone in ServiceNow must be UTC for the window to line up)."""
        ci_q = _ci_clause(ci_ids)
        window = f"opened_atBETWEEN{_snow_date(start)}@{_snow_date(end)}"
        if ci_q and "^NQ" in ci_q:
            q = "^NQ".join(f"{part}^{window}" for part in ci_q.split("^NQ"))
        elif ci_q:
            q = f"{ci_q}^{window}"
        else:
            q = window
        requested = set(ci_ids)
        fields = (
            "number,sys_id,state,cmdb_ci,cmdb_ci.name,short_description,opened_at,"
            "priority,resolved_at,parent_incident,assignment_group"
        )
        return [
            Incident(
                number=r["number"],
                sys_id=str(r.get("sys_id", "")),
                state=str(r.get("state", "")),
                ci=_row_ci(r, requested),
                short_description=str(r.get("short_description", "")),
                opened_at=parse_snow_dt(r.get("opened_at")),
                priority=str(r.get("priority") or ""),
                resolved_at=parse_snow_dt(r.get("resolved_at")),
                parent_sys_id=_ref_value(r.get("parent_incident")),
                assignment_group=_ref_value(r.get("assignment_group")),
            )
            for r in self._paged("incident", q, fields=fields)
        ]

    def requests(self, ci_ids: list[str], start: datetime, end: datetime) -> list[RequestItem]:
        q = _ci_clause(ci_ids)
        requested = set(ci_ids)
        fields = "number,cmdb_ci,cmdb_ci.name,short_description,state"
        return [
            RequestItem(
                number=r["number"],
                ci=_row_ci(r, requested),
                short_description=str(r.get("short_description", "")),
                state=str(r.get("state", "")),
            )
            for r in self._paged("sc_req_item", q, fields=fields)
        ]

    def open_incident_for(self, ci_id: str) -> Incident | None:
        ci_expr = f"cmdb_ci={ci_id}" if is_sys_id(ci_id) else f"cmdb_ci.name={ci_id}"
        rows = self._paged("incident", f"{ci_expr}^active=true", fields="number,sys_id,state,cmdb_ci,cmdb_ci.name")
        if not rows:
            return None
        r = rows[0]
        return Incident(number=r["number"], sys_id=str(r.get("sys_id", "")), state=str(r.get("state", "")), ci=ci_id)

    def create_incident(self, draft: IncidentDraft) -> Incident:
        from sentinel.demo.guard import DemoActionBlocked, is_demo_id

        if is_demo_id(draft.cmdb_ci) or is_demo_id(draft.correlation_id):
            raise DemoActionBlocked("Demo item: not run")
        if draft.correlation_id:
            existing = self._request(
                "GET",
                "/api/now/table/incident",
                params={
                    "sysparm_query": f"correlation_id={draft.correlation_id}",
                    "sysparm_limit": "1",
                },
            ).get("result", [])
            if existing:
                r = existing[0]
                return Incident(
                    number=r["number"],
                    sys_id=str(r.get("sys_id", "")),
                    state=str(r.get("state", "New")),
                    ci=draft.cmdb_ci,
                    short_description=draft.short_description,
                )

        cmdb_ci = self._resolve_ci_sys_id(draft.cmdb_ci)
        data = self._request(
            "POST",
            "/api/now/table/incident",
            json={
                "short_description": draft.short_description,
                "description": draft.description,
                "assignment_group": draft.assignment_group,
                "cmdb_ci": cmdb_ci,
                "priority": str(draft.priority),
                "correlation_id": draft.correlation_id,
            },
        )["result"]
        return Incident(
            number=data["number"],
            sys_id=str(data.get("sys_id", "")),
            state=str(data.get("state", "New")),
            ci=draft.cmdb_ci,
            short_description=draft.short_description,
        )

    def link(self, parent: Incident, child: Incident) -> None:
        self._request(
            "PATCH",
            f"/api/now/table/incident/{child.sys_id}",
            json={"parent_incident": parent.sys_id},
        )

    def attach(self, incident: Incident, filename: str, png: bytes) -> None:
        self._request(
            "POST",
            "/api/now/attachment/file",
            params={"table_name": "incident", "table_sys_id": incident.sys_id, "file_name": filename},
            content=png,
            headers={"Content-Type": "image/png"},
        )

    def add_work_note(self, incident: Incident, text: str) -> None:
        self._request(
            "PATCH",
            f"/api/now/table/incident/{incident.sys_id}",
            json={"work_notes": text},
        )


def _snow_date(dt: datetime) -> str:
    """A time in ServiceNow encoded-query form: javascript:gs.dateGenerate('yyyy-mm-dd','hh:mm:ss')."""
    return f"javascript:gs.dateGenerate('{dt:%Y-%m-%d}','{dt:%H:%M:%S}')"


def _ref(val) -> str:
    """A reference field as text: the sys_id, also when an instance still sends {link, value}."""
    if isinstance(val, dict):
        return str(val.get("value") or val.get("display_value") or "")
    return str(val or "")


def _row_ci(row: dict, requested: set[str]) -> str:
    """Return the CI identifier in the form the inventory uses (name when known, else sys_id)."""
    name = str(row.get("cmdb_ci.name") or "").strip()
    if name and name in requested:
        return name
    raw = row.get("cmdb_ci")
    if isinstance(raw, dict):
        disp = str(raw.get("display_value") or "").strip()
        if disp and disp in requested:
            return disp
    return _ref(raw) or name
