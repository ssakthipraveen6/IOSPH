"""stg_demo rows for the Open issues view and the server OS donut on Versions & drift."""
from __future__ import annotations

from datetime import datetime, timedelta
import json

from sqlalchemy import delete
from sqlalchemy.orm import Session

from sentinel.inventory.loader import Inventory
from sentinel.issues.models import IssueRow
from sentinel.issues.sync import STATUS_SECTION
from sentinel.packs.facts import PackFactRow
from sentinel.settings_store import SettingRow
from sentinel.versions.host_os import host_groups, os_label

# (app, source, key, title, status, priority, kind, assignee, labels, days since update)
_ISSUES = [
    ("demo-jenkins", "jira", "DEMOJNK-412", "Controller 2 runs out of heap during nightly builds", "In Progress", "Highest", "Bug", "Priya N", ["memory"], 0),
    ("demo-jenkins", "jira", "DEMOJNK-398", "Upgrade controllers to 2.452.1 (CVE fix)", "To Do", "High", "Task", None, ["upgrade"], 3),
    ("demo-jenkins", "jira", "DEMOJNK-377", "Windows build agents lose NAS mapping after reboot", "In Progress", "High", "Bug", "Tom W", ["nas"], 6),
    ("demo-jenkins", "jira", "DEMOJNK-301", "Clean up unused credentials in folder Platform", "To Do", "Low", "Task", None, [], 44),
    ("demo-jenkins", "github", "demo-org/jenkins-shared-library#88", "dockerBuild() ignores proxy settings", "Open", "P2", None, "dev-alice", ["bug", "P2"], 2),
    ("demo-jenkins", "github", "demo-org/jenkins-shared-library#71", "Add retry to artifactory upload step", "Open", None, None, None, ["enhancement"], 35),
    ("demo-artifactory", "jira", "DEMOART-233", "Slow AQL queries on remote repo index", "In Progress", "Highest", "Bug", "Ken M", ["performance"], 1),
    ("demo-artifactory", "jira", "DEMOART-220", "Licence renewal: 250 seats expire this month", "To Do", "High", "Task", "Praveen", ["licence"], 4),
    ("demo-artifactory", "jira", "DEMOART-198", "Filestore usage at 82 % on NAS share", "To Do", "Medium", "Task", None, ["capacity"], 9),
    ("demo-bitbucket", "jira", "DEMOSCM-145", "Pull request merge checks time out for big repos", "In Review", "High", "Bug", "Lee C", [], 2),
    ("demo-bitbucket", "jira", "DEMOSCM-139", "Mirror farm sync lag over 10 minutes in APAC", "To Do", "Medium", "Bug", None, ["mirror"], 12),
    ("demo-bitbucket", "github", "demo-org/bitbucket-hooks#19", "Pre-receive hook rejects valid tags", "Open", "P1", None, "dev-bob", ["bug", "P1"], 1),
    ("demo-github", "github", "demo-org/ghe-actions-runners#203", "Runner scale set stuck at 0 after node pool upgrade", "Open", "P1", None, "dev-carol", ["bug", "P1"], 0),
    ("demo-github", "github", "demo-org/ghe-actions-runners#190", "Pin runner image to a digest", "Open", "P3", None, None, ["P3"], 21),
    ("demo-github", "github", "demo-org/ghe-config#57", "Rotate the GHES backup-utils SSH key", "Open", None, None, None, ["security"], 60),
]

_SYNC = [
    ("demo-jenkins", "jira", True, None),
    ("demo-jenkins", "github", True, None),
    ("demo-artifactory", "jira", True, None),
    ("demo-bitbucket", "jira", True, None),
    ("demo-bitbucket", "github", False, "GitHub (demo-org/bitbucket-hooks) refused the token (HTTP 401)"),
    ("demo-github", "github", True, None),
]


def seed_issues(s: Session, now: datetime) -> int:
    for app, source, key, title, status, prio, kind, who, labels, days in _ISSUES:
        if source == "jira":
            url = f"https://jira.demo.invalid/browse/{key}"
        else:
            repo, num = key.split("#")
            url = f"https://github.demo.invalid/{repo}/issues/{num}"
        updated = now - timedelta(days=days, hours=2)
        s.merge(IssueRow(
            id=f"{app}|{source}|{key}", app=app, source=source, key=key, title=title, status=status,
            priority=prio, kind=kind, assignee=who, labels=labels, url=url,
            created_at=updated - timedelta(days=20), updated_at=updated, synced_at=now,
        ))
    # The failed GitHub read keeps the rows it had before.
    counts = {(a, src): sum(1 for i in _ISSUES if i[0] == a and i[1] == src) for a, src, _ok, _e in _SYNC}
    row = s.get(SettingRow, STATUS_SECTION)
    data = {k: v for k, v in (row.data if row else {}).items() if not k.startswith("demo-")}
    for app, source, ok, err in _SYNC:
        data[f"{app}:{source}"] = {
            "at": (now - timedelta(minutes=4) if ok else now - timedelta(hours=3)).isoformat(),
            "ok": ok, "count": counts[(app, source)] if ok else 0, "error": err,
        }
    if row is None:
        s.add(SettingRow(section=STATUS_SECTION, data=data))
    else:
        row.data = data
    return len(_ISSUES)


def _os_for(host: str, os_family: str, idx: int) -> tuple[str, str, str]:
    """A believable OS per demo host, with a few that drift from their group or near end of support."""
    if os_family == "windows":
        if host in ("demo-jnk-win-07", "demo-jnk-win-15"):
            return "Windows Server 2016 Datacenter", "windows", "1607"
        if host == "demo-jnk-ctl-03":
            return "Windows Server 2019 Datacenter", "windows", "1809"
        return "Windows Server 2022 Datacenter", "windows", "21H2"
    if host == "demo-jnk-lnx-02":
        return "Red Hat Enterprise Linux", "rhel", "7.9"
    if host.endswith("-db-01") or idx % 9 == 4:
        return "Red Hat Enterprise Linux", "rhel", "8.10"
    return "Red Hat Enterprise Linux", "rhel", "9.4"


def seed_host_os(s: Session, inv: Inventory, now: datetime) -> int:
    groups = host_groups(inv)
    n = 0
    for idx, host in enumerate(sorted(groups)):
        if not host.startswith("demo-"):
            continue
        app = groups[host][0]
        name, os_id, version = _os_for(host, inv.host_os.get(host, "linux"), idx)
        label, product, pversion = os_label(name, os_id, version)
        detail = json.dumps({"name": name, "id": os_id, "version": version, "build": "", "product": product, "product_version": pversion})
        row = s.query(PackFactRow).filter_by(app=app, kind="host_os", key=host).first()
        if row is None:
            s.add(PackFactRow(app=app, kind="host_os", key=host, value=label, detail_json=detail, updated_at=now))
        else:
            row.value, row.detail_json, row.updated_at = label, detail, now
        n += 1
    return n


def purge_issues(s: Session) -> int:
    n = int(s.execute(delete(IssueRow).where(IssueRow.app.like("demo-%"))).rowcount or 0)
    row = s.get(SettingRow, STATUS_SECTION)
    if row is not None:
        row.data = {k: v for k, v in (row.data or {}).items() if not k.startswith("demo-")}
    return n


# Golden journey runs shown on Health checks → Journeys (stored like the worker stores them).
_JOURNEYS = [
    ("demo-jenkins", "login-and-build", True, [("Open sign-in page", 210.0), ("Sign in", 640.0), ("Start smoke build", 2350.0)], None),
    ("demo-artifactory", "upload-download", False, [("Ping", 95.0), ("Upload 1 MB", 4120.0), ("Download it back", 0.0)],
     (1, "HTTP 507 from /artifactory/api/deploy: Insufficient Storage")),
    ("demo-bitbucket", "clone", True, [("Clone demo repo", 1810.0)], None),
]


def seed_journeys(s: Session, now: datetime) -> int:
    from sentinel.journeys.schedule import SECTION, journey_key

    row = s.get(SettingRow, SECTION)
    data = {k: v for k, v in (row.data if row else {}).items() if not k.startswith("demo-")}
    for i, (app, name, ok, steps, fail) in enumerate(_JOURNEYS):
        run_id = f"demo{i:04d}"
        recs = []
        for n, (step, ms) in enumerate(steps):
            failed_here = fail is not None and n == fail[0]
            skipped = fail is not None and n > fail[0]
            recs.append({
                "id": f"step-{n}", "name": step, "ms": ms, "ok": not failed_here and not skipped,
                "state": "failed" if failed_here else "skipped" if skipped else "ok",
                "error": fail[1] if failed_here else "skipped after previous failure" if skipped else None, "attrs": {},
            })
        failed = recs[fail[0]] if fail else None
        data[journey_key(app, name)] = {
            "app": app, "journey": name, "component": None, "ok": ok,
            "at": (now - timedelta(minutes=2 + i)).isoformat().replace("+00:00", "Z"), "run_id": run_id,
            "duration_ms": sum(r["ms"] for r in recs), "steps": recs,
            "failed_step": {"id": failed["id"], "name": failed["name"], "error": failed["error"]} if failed else None,
            "screenshot": None,
        }
    if row is None:
        s.add(SettingRow(section=SECTION, data=data))
    else:
        row.data = data
    return len(_JOURNEYS)


def purge_journeys(s: Session) -> int:
    from sentinel.journeys.schedule import SECTION

    row = s.get(SettingRow, SECTION)
    if row is None:
        return 0
    before = len(row.data or {})
    row.data = {k: v for k, v in (row.data or {}).items() if not k.startswith("demo-")}
    return before - len(row.data)


def seed_dynatrace(s: Session, now: datetime) -> int:
    """Two open problems as the optional Dynatrace feed would store them."""
    from sentinel.connectors.dynatrace_sync import SECTION

    def item(n: int, title: str, severity: str, impact: str, app: str, entity: str, mins: int) -> dict:
        return {
            "id": f"demo-dt-{n}", "display_id": f"P-DEMO{n}", "title": title, "severity": severity,
            "source": "From Dynatrace", "impact": impact, "status": "OPEN",
            "started_at": (now - timedelta(minutes=mins)).isoformat().replace("+00:00", "Z"),
            "zones": ["Demo DevOps"], "entities": [entity], "url": "", "apps": [app],
        }

    items = [
        item(1, "Response time degradation", "PERFORMANCE", "SERVICES", "demo-artifactory", "demo-art-app-01", 35),
        item(2, "Long garbage-collection time", "RESOURCE_CONTENTION", "INFRASTRUCTURE", "demo-jenkins", "demo-jnk-ctl-01", 80),
    ]
    row = s.get(SettingRow, SECTION)
    data = dict(row.data or {}) if row else {}
    data["items"] = [i for i in data.get("items") or [] if not str(i.get("id", "")).startswith("demo-")] + items
    if row is None:
        s.add(SettingRow(section=SECTION, data=data))
    else:
        row.data = data
    return len(items)


def purge_dynatrace(s: Session) -> int:
    from sentinel.connectors.dynatrace_sync import SECTION

    row = s.get(SettingRow, SECTION)
    if row is None:
        return 0
    data = dict(row.data or {})
    before = len(data.get("items") or [])
    data["items"] = [i for i in data.get("items") or [] if not str(i.get("id", "")).startswith("demo-")]
    row.data = data
    return before - len(data["items"])
