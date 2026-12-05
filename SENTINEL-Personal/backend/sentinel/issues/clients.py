"""Read-only clients for open issues: Jira (Data Center or Cloud) and GitHub (or Enterprise)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Any

import httpx

JIRA_FIELDS = "summary,status,priority,assignee,labels,issuetype,created,updated"
_PAGE = 100
_PRIORITY_LABEL = re.compile(r"^(p[0-4]|sev[0-4]|priority[:/ _-].+|critical|high|medium|low)$", re.IGNORECASE)


class IssueSourceError(Exception):
    """The issue tracker refused or failed; the message is shown in the view."""


@dataclass
class Issue:
    source: str
    key: str
    title: str
    status: str
    url: str
    priority: str | None = None
    kind: str | None = None
    assignee: str | None = None
    labels: list[str] = field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    s = str(value).replace("Z", "+00:00")
    # Jira sends +0000 without a colon.
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _check(resp: httpx.Response, what: str) -> None:
    if resp.status_code in (401, 403):
        raise IssueSourceError(f"{what} refused the token (HTTP {resp.status_code})")
    if resp.status_code == 404:
        raise IssueSourceError(f"{what} answered 404 (wrong URL, project or repository, or no access)")
    if resp.status_code == 400:
        raise IssueSourceError(f"{what} rejected the query (HTTP 400): check the project key or JQL")
    if resp.status_code != 200:
        raise IssueSourceError(f"{what} answered HTTP {resp.status_code}")


def jira_jql(project: str | None, jql: str | None) -> str:
    if jql:
        return jql
    return f'project = "{project}" AND statusCategory != Done ORDER BY priority DESC, updated DESC'


class JiraClient:
    def __init__(self, base_url: str, http: httpx.Client, api: str = "server") -> None:
        self.base = base_url.rstrip("/")
        self.http = http
        self.api = api

    def open_issues(self, jql: str, limit: int) -> list[Issue]:
        out: list[Issue] = []
        if self.api == "cloud":
            token: str | None = None
            while len(out) < limit:
                params: dict[str, Any] = {"jql": jql, "fields": JIRA_FIELDS, "maxResults": _PAGE}
                if token:
                    params["nextPageToken"] = token
                data = self._get("/rest/api/3/search/jql", params)
                out += [self._issue(i) for i in data.get("issues") or []]
                token = data.get("nextPageToken")
                if data.get("isLast", True) or not token:
                    break
        else:
            start = 0
            while len(out) < limit:
                data = self._get("/rest/api/2/search", {"jql": jql, "fields": JIRA_FIELDS, "maxResults": _PAGE, "startAt": start})
                page = data.get("issues") or []
                out += [self._issue(i) for i in page]
                start += len(page)
                if not page or start >= int(data.get("total", 0)):
                    break
        return out[:limit]

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = self.http.get(self.base + path, params=params, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise IssueSourceError(f"Jira cannot be reached ({type(exc).__name__})") from exc
        _check(resp, "Jira")
        return resp.json()

    def _issue(self, raw: dict[str, Any]) -> Issue:
        f = raw.get("fields") or {}

        def name(obj: Any, key: str = "name") -> str | None:
            return obj.get(key) if isinstance(obj, dict) else None

        return Issue(
            source="jira",
            key=str(raw.get("key")),
            title=str(f.get("summary") or ""),
            status=name(f.get("status")) or "Open",
            url=f"{self.base}/browse/{raw.get('key')}",
            priority=name(f.get("priority")),
            kind=name(f.get("issuetype")),
            assignee=name(f.get("assignee"), "displayName"),
            labels=[str(x) for x in f.get("labels") or []],
            created_at=_parse_time(f.get("created")),
            updated_at=_parse_time(f.get("updated")),
        )


class GithubClient:
    def __init__(self, api_url: str, http: httpx.Client) -> None:
        self.base = api_url.rstrip("/")
        self.http = http

    def open_issues(self, repo: str, labels: list[str], limit: int) -> list[Issue]:
        out: list[Issue] = []
        page = 1
        while len(out) < limit:
            params: dict[str, Any] = {"state": "open", "per_page": _PAGE, "page": page, "sort": "updated"}
            if labels:
                params["labels"] = ",".join(labels)
            try:
                resp = self.http.get(f"{self.base}/repos/{repo}/issues", params=params,
                                     headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
            except httpx.HTTPError as exc:
                raise IssueSourceError(f"GitHub cannot be reached ({type(exc).__name__})") from exc
            _check(resp, f"GitHub ({repo})")
            items = resp.json() or []
            out += [self._issue(repo, i) for i in items if "pull_request" not in i]
            if len(items) < _PAGE:
                break
            page += 1
        return out[:limit]

    @staticmethod
    def _issue(repo: str, raw: dict[str, Any]) -> Issue:
        labels = [str(lb.get("name")) for lb in raw.get("labels") or [] if isinstance(lb, dict)]
        priority = next((lb for lb in labels if _PRIORITY_LABEL.match(lb)), None)
        assignee = (raw.get("assignee") or {}).get("login")
        return Issue(
            source="github",
            key=f"{repo}#{raw.get('number')}",
            title=str(raw.get("title") or ""),
            status="Open",
            url=str(raw.get("html_url") or ""),
            priority=priority,
            kind=None,
            assignee=assignee,
            labels=labels,
            created_at=_parse_time(raw.get("created_at")),
            updated_at=_parse_time(raw.get("updated_at")),
        )
