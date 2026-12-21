"""Seed and purge database rows for the stg_demo environment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from sqlalchemy import delete, select

from sentinel.actions.runner import ActionRunRow
from sentinel.alerts.engine import AlertRow
from sentinel.alerts.rules import AlertRuleRow
from sentinel.api.dashboards import DashboardRow
from sentinel.settings_store import SettingRow
from sentinel.approvals.requests import RequestRow
from sentinel.audit import AuditEvent
from sentinel.config import Settings
from sentinel.correlate.engine import ProblemRow
from sentinel.demo.correlation_seed import host_apps, purge_correlation, seed_correlation
from sentinel.demo.issues_seed import (
    purge_dynatrace,
    purge_issues,
    purge_journeys,
    seed_dynatrace,
    seed_host_os,
    seed_issues,
    seed_journeys,
)
from sentinel.db import Base, make_engine, make_session_factory, pool_options
from sentinel.fleet import AgentRow
from sentinel.changes_store import HostChangeRow
from sentinel.inventory.loader import InventoryStore
from sentinel.itsm.models import ChangeRow
from sentinel.maintenance import MaintenanceWindowRow
from sentinel.oncall.rota import OncallShiftRow
from sentinel.packs.facts import PackFactRow
from sentinel.predict.store import AnomalyRow, BaselineRow, LogPatternRow
from sentinel.security.scan import CveFindingRow


def _assert_safe_for_seed(settings: Settings) -> None:
    if settings.environment == "prod":
        raise RuntimeError("Refusing to seed demo data in prod")
    if not settings.demo_env:
        raise RuntimeError("Refusing to seed demo data when SENTINEL_DEMO_ENV is false")


def purge_demo(settings: Settings, delete_metrics: bool = False) -> dict[str, int]:
    """Delete all demo-* rows from the database (and optionally VictoriaMetrics stg_demo series)."""
    engine = make_engine(settings.database_url, settings.database_password_secret, pool_options(settings))
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    sf = make_session_factory(engine)
    deleted: dict[str, int] = {}

    with sf() as s:
        targets = [
            ("problems", ProblemRow, ProblemRow.id.like("demo-%")),
            ("alerts", AlertRow, AlertRow.id.like("demo-%")),
            ("oncall_shifts", OncallShiftRow, OncallShiftRow.primary.like("demo-%")),
            ("changes", ChangeRow, ChangeRow.number.like("DEMO-%")),
            ("maintenance_windows", MaintenanceWindowRow, MaintenanceWindowRow.id.like("demo-%")),
            ("requests", RequestRow, RequestRow.id.like("demo-%")),
            ("action_runs", ActionRunRow, ActionRunRow.id.like("demo-%")),
            ("pack_facts", PackFactRow, PackFactRow.app.like("demo-%")),
            ("cve_findings", CveFindingRow, CveFindingRow.host.like("demo-%")),
            ("host_changes", HostChangeRow, HostChangeRow.host.like("demo-%")),
            ("agents", AgentRow, AgentRow.host.like("demo-%")),
            ("baselines", BaselineRow, BaselineRow.id.like("demo-%")),
            ("anomalies", AnomalyRow, AnomalyRow.id.like("demo-%")),
            ("log_patterns", LogPatternRow, LogPatternRow.id.like("demo-%")),
            ("audit_events", AuditEvent, AuditEvent.actor == "demo-seed"),
            ("dashboards", DashboardRow, DashboardRow.id.like("demo-%")),
            ("alert_rules", AlertRuleRow, AlertRuleRow.id.like("demo-%")),
        ]
        for name, model, cond in targets:
            res = s.execute(delete(model).where(cond))
            deleted[name] = int(res.rowcount or 0)
        deleted.update(purge_correlation(s))
        deleted["open_issues"] = purge_issues(s)
        deleted["journey_runs"] = purge_journeys(s)
        deleted["dynatrace_problems"] = purge_dynatrace(s)

        row = s.scalars(select(SettingRow).where(SettingRow.section == "report_schedules")).first()
        if row and isinstance(row.data, dict) and isinstance(row.data.get("schedules"), list):
            before = len(row.data["schedules"])
            kept = [sc for sc in row.data["schedules"] if not str(sc.get("id") or sc.get("name") or "").startswith("demo-")]
            if len(kept) != before:
                row.data = {"schedules": kept}
            deleted["report_schedules"] = before - len(kept)
        s.commit()

    if delete_metrics:
        from sentinel.net import make_client
        from sentinel.stores.metrics import victoria_auth

        nodes = settings.victoria_nodes or [settings.victoria_url]
        with make_client(settings, timeout=10.0, auth=victoria_auth(settings)) as client:
            for node in nodes:
                try:
                    client.post(f"{node.rstrip('/')}/api/v1/admin/tsdb/delete_series", params={"match[]": '{sentinel_env="stg_demo"}'})
                    deleted[f"vm:{node}"] = 1
                except Exception:
                    deleted[f"vm:{node}"] = 0
    return deleted


def seed_demo(settings: Settings, reset: bool = False) -> dict[str, int]:
    """Populate realistic stg_demo rows across every UI table."""
    _assert_safe_for_seed(settings)
    if reset:
        purge_demo(settings, delete_metrics=False)

    engine = make_engine(settings.database_url, settings.database_password_secret, pool_options(settings))
    if settings.database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    sf = make_session_factory(engine)

    inv_store = InventoryStore(settings.demo_inventory_dir, default_env="stg_demo")
    inv_store.reload()
    inv = inv_store.everything
    now = datetime.now(timezone.utc)
    counts: dict[str, int] = {}

    with sf() as s:
        # 1. Older resolved problems (history). The open ones come from correlation_seed.
        problems = [
            ProblemRow(
                id="demo-prob-3", status="resolved", root="demo-jenkins/db", layer="database", confidence=0.88,
                candidates=[{"component_id": "demo-jenkins/db", "score": 18.0, "reasons": ["fan_out"]}],
                affected_components=["demo-jenkins/db"], affected_apps=["demo-jenkins"], at_risk_apps=[],
                started_at=now - timedelta(days=2), likely_change="DEMO-CHG-002", alerts=["demo-alert-4"], folded_alerts=1, verdict="confirmed",
            ),
            ProblemRow(
                id="demo-prob-4", status="resolved", root="demo-artifactory/db", layer="database", confidence=0.76,
                candidates=[{"component_id": "demo-artifactory/db", "score": 12.0, "reasons": ["started_first"]}],
                affected_components=["demo-artifactory/db"], affected_apps=["demo-artifactory"], at_risk_apps=[],
                started_at=now - timedelta(days=4), likely_change=None, alerts=["demo-alert-5"], folded_alerts=1, verdict="confirmed",
            ),
            ProblemRow(
                id="demo-prob-5", status="resolved", root="demo-bitbucket/app", layer="app", confidence=0.64,
                candidates=[{"component_id": "demo-bitbucket/app", "score": 10.0, "reasons": ["started_first"]}],
                affected_components=["demo-bitbucket/app"], affected_apps=["demo-bitbucket"], at_risk_apps=[],
                started_at=now - timedelta(days=7), likely_change=None, alerts=["demo-alert-6"], folded_alerts=1, verdict="rejected", actual_root="demo-bitbucket/db",
            ),
            ProblemRow(
                id="demo-prob-6", status="resolved", root="demo-github/vip", layer="edge", confidence=0.84,
                candidates=[{"component_id": "demo-github/vip", "score": 15.0, "reasons": ["vip_vs_local"]}],
                affected_components=["demo-github/vip"], affected_apps=["demo-github"], at_risk_apps=[],
                started_at=now - timedelta(days=10), likely_change="DEMO-CHG-003", alerts=["demo-alert-7"], folded_alerts=1, verdict="confirmed",
            ),
        ]
        for p in problems:
            s.merge(p)
        counts["problems"] = len(problems)

        # 2. Alerts (15)
        comps = [cid for cid in inv.components if cid != "demo-imagebuilder/spare"]
        for i in range(1, 16):
            cid = comps[(i - 1) % len(comps)]
            is_open = i <= 5
            sev = ("critical", "warning", "critical", "warning", "info")[(i - 1) % 5]
            s.merge(
                AlertRow(
                    id=f"demo-alert-{i}",
                    rule_id=f"demo-rule-{(i % 3) + 1}",
                    component_id=cid,
                    started_at=now - timedelta(minutes=10 * i),
                    ended_at=None if is_open else now - timedelta(minutes=5 * i),
                    severity=sev,
                    last_value=95.0 if sev == "critical" else 72.0,
                    acknowledged_by="demo-operator" if i in (1, 2) else None,
                    acknowledged_at=now - timedelta(minutes=5) if i in (1, 2) else None,
                    escalated_at=now - timedelta(minutes=2) if i == 3 else None,
                )
            )
        counts["alerts"] = 15

        # 3. On-call shifts (14 days)
        regions = list(dict.fromkeys(["DEMO", settings.oncall_region]))
        for d in range(14):
            dt = (now + timedelta(days=d)).date()
            for reg in regions:
                s.merge(
                    OncallShiftRow(
                        shift_date=dt,
                        region=reg,
                        primary="demo-primary@example.com",
                        secondary="demo-secondary@example.com",
                        manager="demo-manager@example.com",
                    )
                )
        counts["oncall_shifts"] = 14 * len(regions)

        # 4. Changes (10)
        for i in range(1, 11):
            is_future = i >= 8
            start_at = now + timedelta(hours=4 * (i - 7)) if is_future else now - timedelta(hours=3 * i)
            if i == 1:
                start_at = now - timedelta(minutes=45)  # inside the demo-prb-nas change window
            s.merge(
                ChangeRow(
                    number=f"DEMO-CHG-{i:03d}",
                    ci="DEMO-CI-NAS-EMEA" if i == 1 else f"DEMO-CI-JNK-CTL-{(i % 3) + 1}",
                    short_description=f"Demo change #{i} on stg_demo infrastructure",
                    state="Scheduled" if is_future else "Closed",
                    planned_start=start_at,
                    planned_end=start_at + timedelta(hours=1),
                    closed_at=None if is_future else start_at + timedelta(minutes=30),
                )
            )
        counts["changes"] = 10

        # 5. Maintenance windows (3: past, active, upcoming)
        mws = [
            MaintenanceWindowRow(id="demo-mw-past", scope={"app": "demo-bitbucket"}, start=now - timedelta(days=2), end=now - timedelta(days=2, hours=-2), reason="Monthly OS patching", created_by="demo-seed"),
            MaintenanceWindowRow(id="demo-mw-active", scope={"app": "demo-teamcity"}, start=now - timedelta(minutes=30), end=now + timedelta(hours=2), reason="Agent upgrade", created_by="demo-seed"),
            MaintenanceWindowRow(id="demo-mw-future", scope={"app": "demo-fortify"}, start=now + timedelta(days=1), end=now + timedelta(days=1, hours=2), reason="DB vacuum", created_by="demo-seed"),
        ]
        for mw in mws:
            s.merge(mw)
        counts["maintenance_windows"] = 3

        # 6. Requests / approvals (4)
        reqs = [
            RequestRow(id="demo-req-1", kind="fix_action", subject={"component_id": "demo-jenkins/controller-1", "action_id": "demo-restart-ctl"}, risk="low", requested_by="demo-viewer", state="pending", approvals=[], emergency=False),
            RequestRow(id="demo-req-2", kind="incident", subject={"short_description": "Demo NAS latency spike", "cmdb_ci": "DEMO-CI-NAS-EMEA", "owner": {"assignment_group": "storage"}}, priority=1, risk="normal", requested_by="demo-operator", state="pending", approvals=[{"by": "demo-op", "role": "operator", "at": now.isoformat()}], emergency=True),
            RequestRow(id="demo-req-3", kind="fix_action", subject={"component_id": "demo-artifactory/app", "action_id": "demo-art-cleanup"}, risk="low", requested_by="demo-operator", state="approved", approvals=[{"by": "demo-mgr", "role": "manager", "at": now.isoformat()}], emergency=False),
            RequestRow(id="demo-req-4", kind="fix_action", subject={"component_id": "demo-bitbucket/app", "action_id": "demo-bb-gc"}, risk="normal", requested_by="demo-operator", state="rejected", approvals=[{"by": "demo-mgr", "role": "manager", "at": now.isoformat(), "reason": "Wait for maintenance window"}], emergency=False),
        ]
        for rq in reqs:
            s.merge(rq)
        counts["requests"] = 4

        # 7. Action runs (3)
        runs = [
            ActionRunRow(id="demo-run-1", request_id="demo-req-3", component_id="demo-artifactory/app", action_id="demo-art-cleanup", run_by="demo-operator", state="success", started_at=now - timedelta(hours=2), ended_at=now - timedelta(hours=2, minutes=-1), output_tail="Cleaned 4.2 GB"),
            ActionRunRow(id="demo-run-2", request_id="demo-req-4", component_id="demo-bitbucket/app", action_id="demo-bb-gc", run_by="demo-operator", state="failed", started_at=now - timedelta(hours=1), ended_at=now - timedelta(minutes=58), output_tail="Exit code 1"),
            ActionRunRow(id="demo-run-3", request_id="demo-req-1", component_id="demo-jenkins/controller-1", action_id="demo-restart-ctl", run_by="demo-operator", state="running", started_at=now - timedelta(minutes=2), ended_at=now - timedelta(minutes=1), output_tail="Running..."),
        ]
        for ar in runs:
            s.merge(ar)
        counts["action_runs"] = 3

        # 8. Pack facts (versions, licences, certs, counts)
        facts = [
            PackFactRow(app="demo-jenkins", kind="version", key="demo-jnk-ctl-01", value="2.452.1", detail_json=json.dumps({"expected": "2.452.1"})),
            PackFactRow(app="demo-jenkins", kind="version", key="demo-jnk-ctl-02", value="2.440.3", detail_json=json.dumps({"expected": "2.452.1", "drift": True})),
            PackFactRow(app="demo-artifactory", kind="licence", key="artifactory-enterprise", value="25", detail_json=json.dumps({"expires_days": 25, "seats_used": 180, "seats_total": 250})),
            # One licence per demo product app (sample values), so every app shows on Certificates & licences.
            PackFactRow(app="demo-jenkins", kind="licence", key="cloudbees-ci", value="12", detail_json=json.dumps({"expires_days": 12, "seats_used": 410, "seats_total": 500})),
            PackFactRow(app="demo-bitbucket", kind="licence", key="bitbucket-data-center", value="64", detail_json=json.dumps({"expires_days": 64, "seats_used": 2650, "seats_total": 3000})),
            PackFactRow(app="demo-sonarqube", kind="licence", key="sonarqube-enterprise", value="140", detail_json=json.dumps({"expires_days": 140})),
            PackFactRow(app="demo-teamcity", kind="licence", key="teamcity-enterprise", value="5", detail_json=json.dumps({"expires_days": 5, "seats_used": 95, "seats_total": 100})),
            PackFactRow(app="demo-fortify", kind="licence", key="fortify-ssc", value="210", detail_json=json.dumps({"expires_days": 210})),
            PackFactRow(app="demo-nexusiq", kind="licence", key="nexus-iq-server", value="33", detail_json=json.dumps({"expires_days": 33})),
            PackFactRow(app="demo-github", kind="licence", key="github-enterprise-server", value="300", detail_json=json.dumps({"expires_days": 300, "seats_used": 2900, "seats_total": 3200})),
            PackFactRow(app="demo-jenkins", kind="cert", key="demo-jenkins.invalid", value="9", detail_json=json.dumps({"days_left": 9})),
            PackFactRow(app="demo-jenkins", kind="count", key="controllers", value="3", detail_json=json.dumps({"label": "Controllers"})),
            PackFactRow(app="demo-bitbucket", kind="count", key="repositories", value="420", detail_json=json.dumps({"label": "Repositories"})),
            PackFactRow(app="demo-artifactory", kind="count", key="artifacts", value="18450", detail_json=json.dumps({"label": "Artifacts"})),
        ]
        for f in facts:
            existing_f = s.scalars(select(PackFactRow).where(PackFactRow.app == f.app, PackFactRow.kind == f.kind, PackFactRow.key == f.key)).first()
            if existing_f:
                existing_f.value = f.value
                existing_f.detail_json = f.detail_json
                existing_f.updated_at = now
            else:
                s.add(f)
        counts["pack_facts"] = len(facts)
        counts["host_os"] = seed_host_os(s, inv, now)

        # 8b. Open Jira and GitHub issues
        counts["open_issues"] = seed_issues(s, now)
        counts["journey_runs"] = seed_journeys(s, now)
        counts["dynatrace_problems"] = seed_dynatrace(s, now)

        # 9. CVE findings (5)
        cves = [
            ("demo-jnk-ctl-01", "demo-jenkins", "CVE-2026-1001", "CRITICAL", "openssl", "3.0.7", "3.0.13", 9.8),
            ("demo-art-app-01", "demo-artifactory", "CVE-2026-1002", "HIGH", "libxml2", "2.9.13", "2.9.14", 8.1),
            ("demo-bb-app-01", "demo-bitbucket", "CVE-2026-1003", "HIGH", "git", "2.39.1", "2.43.0", 7.8),
            ("demo-sq-app-01", "demo-sonarqube", "CVE-2026-1004", "MEDIUM", "curl", "7.88.1", "8.5.0", 5.3),
            ("demo-gh-srv-01", "demo-github", "CVE-2026-1005", "LOW", "zlib", "1.2.11", "1.3.1", 3.1),
        ]
        for idx, (host, app_id, cve_id, sev, pkg, inst, fixed, cvss) in enumerate(cves, 1):
            s.merge(CveFindingRow(id=f"demo-cve-{idx}", host=host, app=app_id, cve=cve_id, severity=sev, cvss=cvss, package=pkg, installed=inst, fixed=fixed, first_seen=now - timedelta(days=idx), last_seen=now))
        counts["cve_findings"] = len(cves)

        # 10. Host changes (4)
        hc_hosts = [
            ("demo-jnk-ctl-01", "demo-jenkins", "controller-1"),
            ("demo-jnk-ctl-02", "demo-jenkins", "controller-2"),
            ("demo-art-app-01", "demo-artifactory", "app"),
            ("demo-bb-app-01", "demo-bitbucket", "app"),
        ]
        for i, (h, app_id, comp) in enumerate(hc_hosts, 1):
            s.merge(HostChangeRow(id=f"demo-hc-{i}", host=h, app=app_id, component=comp, path="/etc/sentinel/app.conf", change="modified", at=now - timedelta(minutes=20 * i)))
        counts["host_changes"] = len(hc_hosts)

        # 12. Agents (~120 from inventory-demo/, 3 stale, 2 old versions)
        all_hosts = sorted(inv.host_ip.keys())
        apps_of_host = host_apps(inv)
        for idx, h in enumerate(all_hosts):
            stale = idx < 3
            old_ver = idx in (3, 4)
            s.merge(
                AgentRow(
                    host=h,
                    app=apps_of_host.get(h),
                    os=inv.host_os.get(h, "linux"),
                    region="emea",
                    last_seen=now - timedelta(hours=2 if stale else 0, minutes=1),
                    agent_version="0.108.0" if old_ver else "0.114.0",
                    config_hash="demo-hash-1",
                    probe_version="0.1.0",
                    state="silent" if stale else "reporting",
                    version_drift=old_ver,
                    config_drift=idx == 5,
                )
            )
        counts["agents"] = len(all_hosts)
        s.flush()

        # 12a. Anomalies: one per family, open and closed, every confidence (Anomalies view).
        # The worker's anomaly jobs skip demo-* rows (never closed or turned into alerts).
        anomalies = [
            ("demo-anom-1", "demo-jenkins", "pack.queue_length", "slowness", "app", "demo-jenkins", "spike", 40, None, 6.8, "high",
             "Build queue 3.9x longer than usual for this hour"),
            ("demo-anom-2", "demo-artifactory", "host.disk", "resource", "host", "demo-art-db-01", "creep", 300, None, 4.1, "medium",
             "Disk use rising steadily; full in about 6 days at this rate"),
            ("demo-anom-3", "demo-jenkins", "logs.pattern", "logs", "component", "demo-jenkins/controller-1", "cold_start", 25, None, 5.2, "high",
             "New exception: OutOfMemoryError (3 in 10 min, usually 0)"),
            ("demo-anom-4", "demo-sonarqube", "url.total_time", "slowness", "url", "demo-sonarqube/url", "shift", 90, None, 3.4, "medium",
             "Response time moved from ~90 ms to ~400 ms and stayed there"),
            ("demo-anom-5", "demo-bitbucket", "logs.errors", "logs", "component", "demo-bitbucket/app", "spike", 15, None, 2.9, "low",
             "Error lines 2.1x the usual count"),
            ("demo-anom-6", "demo-jenkins", "avi.error_pct", "errors", "avi_vs", "demo-jenkins/vip", "spike", 55, None, 4.6, "high",
             "VIP error responses 6% (usually below 0.5%)"),
            ("demo-anom-7", "demo-teamcity", "host.mem", "resource", "host", "demo-tc-srv-01", "spike", 600, 540, 3.1, "medium",
             "Memory jumped to 94% during the agent upgrade; back to normal"),
            ("demo-anom-8", "demo-fortify", "logs.volume", "logs", "component", "demo-fortify/ssc", "silence", 900, 860, 3.0, "medium",
             "No log lines for 40 minutes (usually ~200 per 10 min)"),
        ]
        for aid, app_id, sig, fam, ekind, ent, det, started_min, ended_min, score, conf, msg in anomalies:
            s.merge(AnomalyRow(
                id=aid, app=app_id, signal=sig, family=fam, entity_kind=ekind, entity=ent, detector=det,
                started=now - timedelta(minutes=started_min),
                last_seen=now - timedelta(minutes=ended_min if ended_min is not None else 1),
                ended=(now - timedelta(minutes=ended_min)) if ended_min is not None else None,
                peak_score=score, confidence=conf, message=msg,
                verdict="real" if aid == "demo-anom-7" else None,
                verdict_by="demo-operator" if aid == "demo-anom-7" else None,
                verdict_at=(now - timedelta(minutes=500)) if aid == "demo-anom-7" else None,
            ))
        counts["anomalies"] = len(anomalies)

        # 12b. Correlation, dependency map and drift (plan C6b).
        counts.update(seed_correlation(s, inv, now))

        # 13. Baselines & log_patterns
        s.merge(BaselineRow(id="demo-base-1", app="demo-artifactory", signal="disk_used_pct", median={"0": 72.0}, mad={"0": 4.0}, updated_at=now))
        s.merge(BaselineRow(id="demo-base-2", app="demo-jenkins", signal="avi_vs_response_ms", median={"0": 24.0}, mad={"0": 3.0}, updated_at=now))
        s.merge(LogPatternRow(id="demo-lp-1", app="demo-jenkins", template="OutOfMemoryError", first_seen=now - timedelta(hours=12), last_seen=now - timedelta(minutes=5), count_10m=3, baseline_10m=1.0))
        counts["baselines"] = 2
        counts["log_patterns"] = 1

        # 14. Audit events (20)
        for i in range(1, 21):
            s.add(AuditEvent(at=now - timedelta(minutes=i * 5), actor="demo-seed", action="demo.seed", target=f"demo-item-{i}", detail={"seq": i}))
        counts["audit_events"] = 20

        # 15. Dashboards (2)
        s.merge(DashboardRow(id="demo-dash-1", title="demo-jenkins-overview", owner="demo-seed", shared=True, panels=[{"title": "Queue length", "promql": "jenkins_queue_length"}]))
        s.merge(DashboardRow(id="demo-dash-2", title="demo-artifactory-storage", owner="demo-seed", shared=True, panels=[{"title": "Storage used %", "promql": "artifactory_storage_used_pct"}]))
        counts["dashboards"] = 2

        # 16. Alert rules (3)
        s.merge(AlertRuleRow(id="demo-rule-1", name="Demo High CPU", kind="promql", query="cpu_used_pct", op=">", threshold=90.0, for_s=300, severity="critical", scope={"component": "demo-imagebuilder/worker"}, notify=["email"], all_of=[]))
        s.merge(AlertRuleRow(id="demo-rule-2", name="Demo NAS Latency", kind="promql", query="nas_latency_ms", op=">", threshold=30.0, for_s=300, severity="warning", scope={"component": "demo-artifactory/nas"}, notify=["email"], all_of=[]))
        s.merge(AlertRuleRow(id="demo-rule-3", name="Demo Jenkins Queue", kind="promql", query="jenkins_queue_length", op=">", threshold=20.0, for_s=300, severity="warning", scope={"app": "demo-jenkins"}, notify=["email"], all_of=[]))
        counts["alert_rules"] = 3

        # 17. Report schedules (2)
        sched_row = s.scalars(select(SettingRow).where(SettingRow.section == "report_schedules")).first()
        demo_scheds = [
            {"id": "demo-weekly", "name": "demo-weekly", "kind": "weekly", "day": 0, "hour": 9, "minute": 0, "timezone": "UTC"},
            {"id": "demo-monthly", "name": "demo-monthly", "kind": "monthly", "day": 1, "hour": 9, "minute": 0, "timezone": "UTC"},
        ]
        if sched_row is None:
            s.add(SettingRow(section="report_schedules", data={"schedules": demo_scheds}))
        else:
            existing_s = list((sched_row.data or {}).get("schedules") or [])
            kept = [sc for sc in existing_s if not str(sc.get("id") or sc.get("name") or "").startswith("demo-")]
            sched_row.data = {"schedules": kept + demo_scheds}
        counts["report_schedules"] = 2

        s.commit()

    return counts
