"""Tests for remaining 6 Dec E2E open items (#8-#16, #18, #19, M7) and Task 13 duplicate checks."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import httpx
import yaml

from sentinel.actions.executors import JenkinsExecutor, jenkins_job_path
from sentinel.alerts.engine import AlertEngine
from sentinel.alerts.rules import AlertRule
from sentinel.auth.ldap import DirectoryUser
from sentinel.collect.agent_config import render_agent_config
from sentinel.config import Settings
from sentinel.correlate.engine import change_relation, correlate
from sentinel.correlate.settings import CorrelationSettings
from sentinel.db import Base, make_engine
import sentinel.models  # noqa: F401
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.inventory.models import AppFile, Component, FixAction
from sentinel.inventory.shared import SharedItem
from sentinel.itsm.models import Change, IncidentDraft
from sentinel.itsm.servicenow import ServiceNow
from sentinel.jobs.correlate_jobs import _sync_changes
from sentinel.main import create_app
from sentinel.stores.logs import LogQuery
from sentinel.stores.metrics import MetricsClient, Sample, StoreUnavailable

NOW = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc)


def test_step1_in_progress_change_wins_correlation_and_shared_path():
    # Change started 40 min before outage, still in Implement -> wins likely_change
    in_prog = Change(
        number="CHG0040001",
        ci="CI-BB",
        short_description="Bitbucket upgrade",
        state="Implement",
        planned_start=NOW - timedelta(minutes=40),
        planned_end=NOW + timedelta(hours=1),
        actual_start=NOW - timedelta(minutes=40),
        actual_end=None,
        closed_at=None,
    )
    stale_open = Change(
        number="CHG0000099",
        ci="CI-BB",
        short_description="Old open change",
        state="Implement",
        planned_start=NOW - timedelta(days=3),
        planned_end=None,
        actual_start=NOW - timedelta(days=3),
        actual_end=None,
        closed_at=None,
    )
    finished = Change(
        number="CHG0040000",
        ci="CI-BB",
        short_description="Earlier patch",
        state="Closed",
        planned_start=NOW - timedelta(minutes=30),
        planned_end=NOW - timedelta(minutes=10),
        actual_start=None,
        actual_end=None,
        closed_at=NOW - timedelta(minutes=10),
    )
    closed_after = Change(
        number="CHG0040002",
        ci="CI-BB",
        short_description="Closed after outage started",
        state="Closed",
        planned_start=NOW - timedelta(minutes=25),
        planned_end=NOW + timedelta(minutes=5),
        actual_start=NOW - timedelta(minutes=25),
        actual_end=NOW + timedelta(minutes=5),
        closed_at=NOW + timedelta(minutes=5),
    )

    lookback_s = 120 * 60
    assert change_relation(in_prog, NOW, lookback_s) == ("in_progress", 40.0)
    assert change_relation(stale_open, NOW, lookback_s) is None
    assert change_relation(finished, NOW, lookback_s) == ("finished", 10.0)
    assert change_relation(closed_after, NOW, lookback_s)[0] == "in_progress"

    comp = Component(id="url", kind="url", name="BB URL", owner_group="devops", snow_ci="CI-BB")
    app = AppFile(schema=2, app="bitbucket", name="Bitbucket", owner_group="devops", snow_ci="CI-BB", components=[comp])
    inv = Inventory(apps={"bitbucket": app}, components={"bitbucket/url": comp})
    graph = DependencyGraph(inv)
    alert = SimpleNamespace(
        id="a1",
        rule_id="bb_down",
        component_id="bitbucket/url",
        started_at=NOW,
        severity="critical",
    )

    probs = correlate([alert], graph, [finished, in_prog, stale_open], NOW, inventory=inv, settings=CorrelationSettings())
    assert len(probs) == 1
    assert probs[0].likely_change == "CHG0040001"
    assert any("in progress, started 40 min before" in r for c in probs[0].candidates for r in c.reasons)

    # Shared path too (shared LDAP used by 2 alerting apps -> _shared_problem claims them)
    from sentinel.correlate.engine import _shared_problem

    sh_item = SharedItem(id="corp-ldap", kind="ldap", name="Corp LDAP", owner_group="iam", snow_ci="CI-LDAP")
    app1 = AppFile(schema=2, app="app1", name="App1", owner_group="devops", snow_ci="CI-APP1", shared=["corp-ldap"])
    app2 = AppFile(schema=2, app="app2", name="App2", owner_group="devops", snow_ci="CI-APP2", shared=["corp-ldap"])
    inv_sh = Inventory(apps={"app1": app1, "app2": app2}, shared={"corp-ldap": sh_item})
    sh_alerts = [
        SimpleNamespace(id="a2", rule_id="ldap_down", component_id="app1/url", started_at=NOW, severity="critical"),
        SimpleNamespace(id="a3", rule_id="ldap_down", component_id="app2/url", started_at=NOW, severity="critical"),
    ]
    sh_chg = Change(
        number="CHG00999",
        ci="CI-LDAP",
        short_description="LDAP maintenance",
        state="Implement",
        planned_start=NOW - timedelta(minutes=20),
        planned_end=NOW + timedelta(minutes=30),
        actual_start=NOW - timedelta(minutes=20),
        actual_end=None,
        closed_at=None,
    )
    sh_prob = _shared_problem(
        lambda r: f"prob-{r}",
        "corp-ldap",
        "network",
        "LDAP down",
        sh_alerts,
        CorrelationSettings(),
        {"app1", "app2"},
        inv_sh,
        [sh_chg],
        None,
    )
    assert sh_prob.likely_change == "CHG00999"
    assert any("in progress, started 20 min before" in r for r in sh_prob.candidates[0].reasons)


def test_step2_servicenow_ci_names_sysids_and_windowed_sync(tmp_path):
    queries: list[str] = []
    posts: list[dict] = []
    sysid = "a" * 32

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/now/table/change_request":
            q = req.url.params.get("sysparm_query", "")
            queries.append(q)
            return httpx.Response(
                200,
                json={
                    "result": [
                        {
                            "number": "CHG101",
                            "cmdb_ci": sysid,
                            "cmdb_ci.name": "CI-BITBUCKET",
                            "short_description": "Upgrade",
                            "state": "Implement",
                            "start_date": "2026-12-06 17:00:00",
                            "work_start": "2026-12-06 17:00:00",
                        }
                    ]
                },
            )
        if req.url.path == "/api/now/table/cmdb_ci":
            queries.append(f"cmdb_ci:{req.url.params.get('sysparm_query', '')}")
            return httpx.Response(200, json={"result": [{"sys_id": "b" * 32}]})
        if req.url.path == "/api/now/table/incident" and req.method == "GET":
            queries.append(f"inc_get:{req.url.params.get('sysparm_query', '')}")
            return httpx.Response(200, json={"result": []})
        if req.url.path == "/api/now/table/incident" and req.method == "POST":
            posts.append(json.loads(req.content))
            return httpx.Response(201, json={"result": {"number": "INC55", "sys_id": "s55", "state": "New"}})
        return httpx.Response(200, json={"result": []})

    sn = ServiceNow(
        "https://snow.local",
        "u",
        "p",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )

    items = sn.changes(["CI-BITBUCKET", sysid], NOW - timedelta(days=90), NOW)
    assert len(items) == 1
    assert items[0].ci == "CI-BITBUCKET"
    assert f"cmdb_ciIN{sysid}" in queries[0]
    assert "cmdb_ci.nameINCI-BITBUCKET" in queries[0]
    assert "^NQ" in queries[0]
    assert "sys_updated_on>=" in queries[0]

    # open_incident_for uses cmdb_ci.name= for names and cmdb_ci= for sys_ids
    sn.open_incident_for("CI-BITBUCKET")
    assert "cmdb_ci.name=CI-BITBUCKET" in queries[-1]
    sn.open_incident_for(sysid)
    assert f"cmdb_ci={sysid}" in queries[-1]

    # create_incident resolves CI name -> sys_id once and caches it
    sn.create_incident(IncidentDraft("Down", "Body", "devops", "CI-BITBUCKET", 1, correlation_id="c1"))
    sn.create_incident(IncidentDraft("Down2", "Body", "devops", "CI-BITBUCKET", 1, correlation_id="c2"))
    assert posts[0]["cmdb_ci"] == "b" * 32
    assert sum(1 for q in queries if q.startswith("cmdb_ci:")) == 1

    # Sync window: first run starts 90d back, second uses last_sync - 10 min
    eng = make_engine(f"sqlite:///{tmp_path / 'sync.db'}")
    Base.metadata.create_all(eng)
    inv_dir = tmp_path / "inv"
    (inv_dir / "apps").mkdir(parents=True)
    (inv_dir / "shared.yaml").write_text("shared: []\n", encoding="utf-8")
    (inv_dir / "apps" / "bitbucket.yaml").write_text(
        "schema: 2\napp: bitbucket\nname: BB\nowner_group: ops\nsnow_ci: CI-BITBUCKET\n",
        encoding="utf-8",
    )
    store = InventoryStore(inv_dir)
    store.reload()

    seen_starts: list[datetime] = []

    class RecordingSnow:
        def changes(self, cis, start, end):
            seen_starts.append(start)
            return items

    ctx = SimpleNamespace(
        settings=Settings(servicenow_url="https://snow.local", inventory_dir=inv_dir),
        snow=RecordingSnow(),
        engine=eng,
        inventory_store=store,
        now=NOW,
    )
    _sync_changes(ctx)
    ctx.now = NOW + timedelta(minutes=5)
    _sync_changes(ctx)
    assert seen_starts[0] == NOW - timedelta(days=90)
    assert seen_starts[1] == NOW - timedelta(minutes=10)


def test_step3_agent_multiline_empty_fallbacks_and_site(tmp_path):
    (tmp_path / "apps").mkdir()
    (tmp_path / "hosts").mkdir()
    (tmp_path / "shared.yaml").write_text("shared: []\n", encoding="utf-8")
    (tmp_path / "apps" / "bb.yaml").write_text(
        """schema: 2
app: bb
name: Bitbucket
owner_group: ops
snow_ci: CI-BB
components:
  - id: web
    kind: server
    name: Web
    owner_group: ops
    site: site2
node_groups:
  - id: workers
    name: Workers
    role: worker
    discovery: hosts
    hosts_from: workers
    expected_count: 1
    site: dr-west
log_rules:
  - source: /var/log/bb/app.log
    min_level: WARN
    multiline_start: '^\\d{4}-\\d{2}-\\d{2}'
""",
        encoding="utf-8",
    )
    (tmp_path / "hosts" / "bb.ini").write_text(
        "[linux]\nbb-01\nbb-w1 sentinel_site=site-ini\n\n[web]\nbb-01\n\n[workers]\nbb-w1\n",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []

    settings = Settings(inventory_dir=tmp_path, ingest_vip="https://vip.local:4318", ingest_fallbacks=[])
    yml = render_agent_config("bb-01", store.current, settings, os_family="linux")
    assert "line_start_pattern: '^\\d{4}-\\d{2}-\\d{2}'" in yml
    assert "- []" not in yml
    assert "value: site2" in yml
    parsed = yaml.safe_load(yml)
    assert parsed["receivers"]["filelog/custom_1"]["multiline"]["line_start_pattern"] == r"^\d{4}-\d{2}-\d{2}"

    yml_win = render_agent_config("bb-w1", store.current, settings, os_family="windows")
    assert "- []" not in yml_win
    assert "value: site-ini" in yml_win


def test_step4_alerts_hold_on_metrics_store_outage_and_error_message():
    down = False

    class FlakyMetrics:
        def instant(self, expr: str):
            if down:
                raise StoreUnavailable("vm down")
            if "absent" in expr:
                return [Sample(labels={}, value=1.0, at=NOW)]
            return [Sample(labels={}, value=95.0, at=NOW)]

    sent: list = []
    thresh = AlertRule(id="r1", name="High CPU", kind="threshold", query="cpu", op=">", threshold=80, for_s=0, severity="critical")
    abs_rule = AlertRule(id="r2", name="Missing", kind="absence", query="absent", op=">", threshold=0, for_s=0, severity="warning")
    engine = AlertEngine([thresh, abs_rule], FlakyMetrics(), send_fn=lambda a, _n: sent.append(a), resolving_s=60)

    engine.tick(NOW)
    assert len(engine.firing_alerts()) == 1
    assert engine.firing_alerts()[0].rule_id == "r1"

    down = True
    for i in range(1, 11):
        engine.tick(NOW + timedelta(minutes=i))
    assert engine.last_all_held is True
    assert engine.last_unknown_count == 2
    assert len(engine.firing_alerts()) == 1
    assert engine.firing_alerts()[0].rule_id == "r1"
    assert len(sent) == 1  # No "resolved" or absence alert during outage

    # Store recovers -> evaluates normally again
    down = False
    engine.tick(NOW + timedelta(minutes=11))
    assert engine.last_all_held is False
    assert engine.last_unknown_count == 0

    # MetricsClient error message difference (#18)
    no_nodes = MetricsClient([])
    try:
        no_nodes.instant("up")
        assert False
    except StoreUnavailable as exc:
        assert "No VictoriaMetrics nodes configured" in str(exc)

    def fail_502(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    all_dead = MetricsClient(
        ["http://vm1:8428"],
        http=httpx.Client(transport=httpx.MockTransport(fail_502)),
    )
    try:
        all_dead.instant("up")
        assert False
    except StoreUnavailable as exc:
        assert "vm1" in str(exc)


def test_step5_jenkins_folder_job_and_versions_no_fill():
    assert jenkins_job_path("a") == "job/a"
    assert jenkins_job_path("a/b") == "job/a/job/b"
    assert jenkins_job_path("a/job/b") == "job/a/job/b"
    assert jenkins_job_path("/a/b/") == "job/a/job/b"

    urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        urls.append(str(req.url.path))
        if req.method == "POST":
            return httpx.Response(201, headers={"Location": "https://jnk.local/queue/item/9"})
        if req.url.path.endswith("/queue/item/9/api/json"):
            return httpx.Response(200, json={"executable": {"number": 42}})
        if req.url.path.endswith("/42/api/json"):
            return httpx.Response(200, json={"building": False, "result": "SUCCESS"})
        return httpx.Response(200, text="ok")

    ex = JenkinsExecutor(
        "https://jnk.local",
        "u",
        "tok",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda _s: None,
    )
    status, _ = ex.execute(FixAction(id="cw", title="Clear", type="jenkins", target="ops/clear-workspace"), "h1", "r1")
    assert status == "done"
    assert "/job/ops/job/clear-workspace/buildWithParameters" in urls[0]

    root = Path(__file__).resolve().parents[3]
    versions = json.loads((root / "infra" / "deploy" / "versions.json").read_text(encoding="utf-8"))
    for k, val in versions["sha256"].items():
        if not k.startswith("_"):
            assert not str(val).startswith("FILL"), k
            assert len(str(val)) == 64


def test_step6_m7_host_per_core_null_and_task13_409_duplicates(tmp_path):
    class FakeDir:
        def authenticate(self, username: str, password: str) -> DirectoryUser:
            groups = {"admin1": ["sentinel-admins"], "op1": ["sentinel-operators"], "op2": ["sentinel-operators"]}[username]
            return DirectoryUser(username=username, display_name=username, email="", groups=groups)

    class SingleAllMetrics:
        def instant(self, expr: str):
            if "system_cpu_utilization" in expr:
                # No cpu label -> cpu_busy_by_host_and_core uses "all"
                return [
                    Sample(labels={"host_name": "h-all", "state": "user"}, value=0.25, at=NOW),
                    Sample(labels={"host_name": "h-all", "state": "idle"}, value=0.75, at=NOW),
                ]
            if "cpu_used_pct" in expr:
                return [Sample(labels={"host_name": "h-all"}, value=25.0, at=NOW)]
            return []

    class EmptyLogs:
        def search(self, _q: LogQuery):
            return []

    (tmp_path / "apps").mkdir()
    (tmp_path / "shared.yaml").write_text("shared: []\n", encoding="utf-8")
    app = create_app(
        Settings(environment="staging", inventory_dir=tmp_path, database_url=f"sqlite:///{tmp_path / 't13.db'}"),
        directory=FakeDir(),
        metrics=SingleAllMetrics(),
        log_store=EmptyLogs(),
    )

    adm = TestClient(app)
    adm.post("/api/auth/login", json={"username": "admin1", "password": "pw"})
    adm.headers["X-CSRF-Token"] = adm.cookies.get("sentinel_csrf", "")

    host_detail = adm.get("/api/hosts/h-all").json()
    assert host_detail["cpu_per_core"] is None
    assert host_detail["cpu_pct"] == 25.0

    # Task 13: duplicate report schedule -> 409
    dup_sched = [
        {"kind": "weekly", "day": 1, "hour": 9, "minute": 0, "timezone": "UTC"},
        {"kind": "weekly", "day": 1, "hour": 9, "minute": 0, "timezone": "UTC"},
    ]
    r_dup = adm.put("/api/reports/schedules", json={"schedules": dup_sched})
    assert r_dup.status_code == 409

    # Task 13: duplicate dashboard title per owner -> 409, different owner -> 200
    op1 = TestClient(app)
    op1.post("/api/auth/login", json={"username": "op1", "password": "pw"})
    op1.headers["X-CSRF-Token"] = op1.cookies.get("sentinel_csrf", "")

    d1 = op1.post("/api/dashboards", json={"title": "My Board", "shared": False, "panels": []})
    assert d1.status_code == 200
    d_dup = op1.post("/api/dashboards", json={"title": "my board ", "shared": True, "panels": []})
    assert d_dup.status_code == 409

    d2 = op1.post("/api/dashboards", json={"title": "Second Board", "shared": False, "panels": []})
    assert d2.status_code == 200
    r_rename = op1.put(f"/api/dashboards/{d2.json()['id']}", json={"title": "My Board", "shared": False, "panels": []})
    assert r_rename.status_code == 409

    op2 = TestClient(app)
    op2.post("/api/auth/login", json={"username": "op2", "password": "pw"})
    op2.headers["X-CSRF-Token"] = op2.cookies.get("sentinel_csrf", "")
    assert op2.post("/api/dashboards", json={"title": "My Board", "shared": False, "panels": []}).status_code == 200
