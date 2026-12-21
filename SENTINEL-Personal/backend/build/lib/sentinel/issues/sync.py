"""sync_issues job: read every app's open Jira and GitHub issues into ``open_issues``.

A successful read replaces that app's rows for that source (closed issues drop out). A
failed read keeps the last rows and records the error, shown on the Open issues view.
The status of each (app, source) is kept in the ``settings`` table, section ``issues_sync``.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from sentinel.config import Settings
from sentinel.inventory.loader import Inventory
from sentinel.issues.clients import GithubClient, Issue, IssueSourceError, JiraClient, jira_jql
from sentinel.issues.models import IssueRow
from sentinel.net import make_client
from sentinel.settings_store import SettingRow

STATUS_SECTION = "issues_sync"
SOURCES = ("jira", "github")


@dataclass
class SyncResult:
    app: str
    source: str
    ok: bool
    count: int
    error: str | None = None


def wanted(inv: Inventory, settings: Settings) -> list[tuple[str, str]]:
    """(app, source) pairs that have YAML config and a configured server."""
    out: list[tuple[str, str]] = []
    for app_id, app in sorted(inv.apps.items()):
        if not app.enabled:
            continue
        if app.issues.jira and (app.issues.jira.project or app.issues.jira.jql) and settings.jira_url:
            out.append((app_id, "jira"))
        if app.issues.github and app.issues.github.repos and settings.github_api_url:
            out.append((app_id, "github"))
    return out


def jira_http(settings: Settings, get_secret: Callable[[str], str]) -> httpx.Client:
    if settings.jira_auth == "basic":
        return make_client(settings, timeout=20.0, auth=(get_secret(settings.jira_user_secret), get_secret(settings.jira_token_secret)))
    return make_client(settings, timeout=20.0, headers={"Authorization": f"Bearer {get_secret(settings.jira_token_secret)}"})


def github_http(settings: Settings, get_secret: Callable[[str], str]) -> httpx.Client:
    return make_client(settings, timeout=20.0, headers={"Authorization": f"Bearer {get_secret(settings.github_token_secret)}"})


def fetch(app_id: str, source: str, inv: Inventory, settings: Settings, clients: dict[str, Any]) -> list[Issue]:
    cfg = inv.apps[app_id].issues
    limit = settings.issues_max_per_app
    if source == "jira":
        assert cfg.jira is not None
        return clients["jira"].open_issues(jira_jql(cfg.jira.project, cfg.jira.jql), limit)
    assert cfg.github is not None
    out: list[Issue] = []
    for repo in cfg.github.repos:
        out += clients["github"].open_issues(repo, cfg.github.labels, limit - len(out))
        if len(out) >= limit:
            break
    return out


def store(session: Session, app_id: str, source: str, issues: list[Issue], now: datetime) -> int:
    session.execute(delete(IssueRow).where(IssueRow.app == app_id, IssueRow.source == source))
    seen: set[str] = set()
    for i in issues:
        row_id = f"{app_id}|{source}|{i.key}"
        if row_id in seen:
            continue
        seen.add(row_id)
        session.add(IssueRow(
            id=row_id, app=app_id, source=source, key=i.key, title=i.title[:500], status=i.status,
            priority=i.priority, kind=i.kind, assignee=i.assignee, labels=i.labels[:20], url=i.url,
            created_at=i.created_at, updated_at=i.updated_at, synced_at=now,
        ))
    return len(seen)


def save_status(session: Session, results: list[SyncResult], now: datetime, keep: set[tuple[str, str]]) -> None:
    row = session.get(SettingRow, STATUS_SECTION)
    old = dict(row.data) if row is not None else {}
    data = {k: v for k, v in old.items() if tuple(k.split(":", 1)) in keep or k.startswith("demo-")}
    for r in results:
        data[f"{r.app}:{r.source}"] = {"at": now.isoformat(), "ok": r.ok, "count": r.count, "error": r.error}
    if row is None:
        session.add(SettingRow(section=STATUS_SECTION, data=data))
    else:
        row.data = data


def sync_issues(
    session: Session,
    inv: Inventory,
    settings: Settings,
    now: datetime,
    get_secret: Callable[[str], str],
    is_on: Callable[[str], bool] = lambda _s: True,
    clients: dict[str, Any] | None = None,
) -> list[SyncResult]:
    pairs = [(a, s) for a, s in wanted(inv, settings) if is_on(s)]
    clients = dict(clients or {})
    results: list[SyncResult] = []
    for source in SOURCES:
        if source in clients or not any(s == source for _a, s in pairs):
            continue
        try:
            if source == "jira":
                clients["jira"] = JiraClient(settings.jira_url, jira_http(settings, get_secret), settings.jira_api)
            else:
                clients["github"] = GithubClient(settings.github_api_url, github_http(settings, get_secret))
        except Exception:
            clients[source] = None
    for app_id, source in pairs:
        if clients.get(source) is None:
            results.append(SyncResult(app_id, source, False, 0, "the token cannot be read from the vault"))
            continue
        try:
            issues = fetch(app_id, source, inv, settings, clients)
        except IssueSourceError as exc:
            results.append(SyncResult(app_id, source, False, 0, str(exc)))
            continue
        results.append(SyncResult(app_id, source, True, store(session, app_id, source, issues, now)))
    # Apps or sources taken out of the YAML: their rows go.
    keep = set(pairs)
    for app_id, source in session.execute(select(IssueRow.app, IssueRow.source).distinct()).all():
        if (app_id, source) not in keep and not app_id.startswith("demo-"):
            session.execute(delete(IssueRow).where(IssueRow.app == app_id, IssueRow.source == source))
    save_status(session, results, now, keep)
    session.commit()
    return results
