from collections.abc import Callable
from datetime import datetime
import time
import httpx

from sentinel.itsm.models import Change, Incident, IncidentDraft, RequestItem, parse_snow_dt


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

        self._http = http or make_client(auth=(user, password), timeout=15.0)
        self._sleep = sleep_fn or time.sleep

    def _request(self, method: str, path: str, **kwargs) -> dict:
        backoffs = (2, 4, 8)
        last_err: Exception | None = None
        for attempt in range(len(backoffs) + 1):
            try:
                resp = self._http.request(method, f"{self.base_url}{path}", **kwargs)
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_err = ItsmUnavailable(f"ServiceNow HTTP {resp.status_code}")
                else:
                    resp.raise_for_status()
                    return resp.json() if resp.content else {}
            except httpx.HTTPError as exc:
                last_err = exc
            if attempt < len(backoffs):
                self._sleep(backoffs[attempt])
        raise ItsmUnavailable(str(last_err))

    def _paged(self, table: str, query: str) -> list[dict]:
        items: list[dict] = []
        offset = 0
        limit = 100
        while True:
            data = self._request(
                "GET",
                f"/api/now/table/{table}",
                params={
                    "sysparm_query": query,
                    "sysparm_limit": str(limit),
                    "sysparm_offset": str(offset),
                    # Reference fields (cmdb_ci) come back as the plain sys_id, not {link, value}.
                    "sysparm_exclude_reference_link": "true",
                },
            )
            page = data.get("result", [])
            items.extend(page)
            if len(page) < limit:
                break
            offset += limit
        return items

    def changes(self, ci_ids: list[str], start: datetime, end: datetime) -> list[Change]:
        q = f"cmdb_ciIN{','.join(ci_ids)}" if ci_ids else ""
        return [
            Change(
                number=r["number"],
                ci=_ref(r.get("cmdb_ci")),
                short_description=str(r.get("short_description", "")),
                state=str(r.get("state", "")),
                planned_start=parse_snow_dt(r.get("start_date")),
                planned_end=parse_snow_dt(r.get("end_date")),
                actual_start=parse_snow_dt(r.get("work_start")),
                actual_end=parse_snow_dt(r.get("work_end")),
                closed_at=parse_snow_dt(r.get("closed_at")),
            )
            for r in self._paged("change_request", q)
        ]

    def incidents(self, ci_ids: list[str], start: datetime, end: datetime) -> list[Incident]:
        """Incidents on these CIs opened between start and end (UTC; the integration user's
        time zone in ServiceNow must be UTC for the window to line up)."""
        parts = [f"cmdb_ciIN{','.join(ci_ids)}"] if ci_ids else []
        parts.append(f"opened_atBETWEEN{_snow_date(start)}@{_snow_date(end)}")
        q = "^".join(parts)
        return [
            Incident(
                number=r["number"],
                sys_id=str(r.get("sys_id", "")),
                state=str(r.get("state", "")),
                ci=_ref(r.get("cmdb_ci")),
                short_description=str(r.get("short_description", "")),
                opened_at=parse_snow_dt(r.get("opened_at")),
            )
            for r in self._paged("incident", q)
        ]

    def requests(self, ci_ids: list[str], start: datetime, end: datetime) -> list[RequestItem]:
        q = f"cmdb_ciIN{','.join(ci_ids)}" if ci_ids else ""
        return [
            RequestItem(
                number=r["number"],
                ci=_ref(r.get("cmdb_ci")),
                short_description=str(r.get("short_description", "")),
                state=str(r.get("state", "")),
            )
            for r in self._paged("sc_req_item", q)
        ]

    def open_incident_for(self, ci_id: str) -> Incident | None:
        rows = self._paged("incident", f"cmdb_ci={ci_id}^active=true")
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

        data = self._request(
            "POST",
            "/api/now/table/incident",
            json={
                "short_description": draft.short_description,
                "description": draft.description,
                "assignment_group": draft.assignment_group,
                "cmdb_ci": draft.cmdb_ci,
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
