"""PROD/STG toggle: every screen shows the chosen environment's data only (30 Nov 2026)."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sentinel.alerts.engine import AlertRow
from sentinel.correlate.engine import ProblemRow
from sentinel.envscope import Scope, current_env, filter_inventory, series_filter
from sentinel.itsm.models import ChangeRow
from sentinel.stores.logs import LogQuery, build_where
from sentinel.stores.metrics import Sample

from tests.api.test_validation2_fixes import StubMetrics, _auth_client

from sentinel.main import create_app

PROD = {"X-Sentinel-Env": "prod"}
STG = {"X-Sentinel-Env": "staging"}


EXAMPLE_APPS = {
    p.stem for p in (Path(__file__).parents[3] / "fixtures/inventory-example" / "apps").glob("*.yaml") if not p.name.startswith("_")
}


def _app(tmp_path, monkeypatch, metrics=None, log_store=None):
    monkeypatch.setenv("SENTINEL_DATABASE_URL", f"sqlite:///{tmp_path}/env.db")
    # A staging install that also shows prod, with unlabelled inventory items treated as prod,
    # matches a prod install for everything this file checks.
    monkeypatch.setenv("SENTINEL_ENVIRONMENTS", '["prod","staging"]')
    monkeypatch.setenv("SENTINEL_INVENTORY_DEFAULT_ENV", "prod")
    app = create_app(log_store=log_store) if log_store else create_app()
    app.state.metrics = metrics or StubMetrics()
    return app


def test_me_lists_both_environments(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    assert client.get("/api/ping").json()["environments"] == ["prod", "staging"]


def test_apps_follow_the_toggle(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    prod = {a["app"] for a in client.get("/api/apps", headers=PROD).json()["apps"]}
    stg = {a["app"] for a in client.get("/api/apps", headers=STG).json()["apps"]}
    # Every example app has a staging URL, so every app shows on STG too.
    assert stg == EXAMPLE_APPS
    assert {"jenkins", "bitbucket", "sonarqube"} <= prod
    stg_jenkins = client.get("/api/apps/jenkins", headers=STG).json()
    ids = {c["id"] for c in stg_jenkins["components"]}
    assert ids == {"jenkins/stg-controller", "jenkins/stg-url"}
    prod_ids = {c["id"] for c in client.get("/api/apps/jenkins", headers=PROD).json()["components"]}
    assert "jenkins/controller-1" in prod_ids and "jenkins/stg-controller" not in prod_ids


def test_unknown_env_header_falls_back_to_the_install_env(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    odd = {a["app"] for a in client.get("/api/apps", headers={"X-Sentinel-Env": "dev"}).json()["apps"]}
    # The install runs as staging, so an unknown value shows staging, never everything.
    assert odd == EXAMPLE_APPS
    stg_jenkins = client.get("/api/apps/jenkins", headers={"X-Sentinel-Env": "dev"}).json()
    assert "jenkins/controller-1" not in {c["id"] for c in stg_jenkins["components"]}


def test_kubernetes_clusters_and_drilldown(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    stg = {c["id"] for c in client.get("/api/kubernetes", headers=STG).json()["clusters"]}
    prod = {c["id"] for c in client.get("/api/kubernetes", headers=PROD).json()["clusters"]}
    assert stg == {"ci-build-stg"}
    assert "ci-build" in prod and "ci-build-stg" not in prod
    assert client.get("/api/kubernetes/ci-build", headers=STG).status_code == 404
    assert client.get("/api/kubernetes/ci-build-stg", headers=STG).status_code == 200


def test_alerts_problems_and_changes_follow_the_toggle(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    s = app.state.session_factory()
    s.add(AlertRow(id="a-prod", rule_id="r", component_id="jenkins/controller-1", severity="critical", started_at=now))
    s.add(AlertRow(id="a-stg", rule_id="r", component_id="jenkins/stg-controller", severity="warning", started_at=now))
    s.add(AlertRow(id="a-app", rule_id="jenkins_api_down", component_id="jenkins", severity="critical", started_at=now))
    s.add(AlertRow(id="a-unknown", rule_id="r", component_id="ghost/x", severity="warning", started_at=now))
    for pid, root in (("p-prod", "jenkins/controller-1"), ("p-stg", "jenkins/stg-controller")):
        s.add(ProblemRow(id=pid, status="open", root=root, layer="app", confidence=0.9, candidates=[],
                         affected_components=[root], affected_apps=["jenkins"], at_risk_apps=[],
                         started_at=now, alerts=[]))
    s.add(ChangeRow(number="CHG-P", ci="CI-JNK-CTL-01", short_description="prod", state="Closed",
                    planned_start=now - timedelta(days=1)))
    s.add(ChangeRow(number="CHG-S", ci="CI-JNK-STG-CTL-01", short_description="stg", state="Closed",
                    planned_start=now - timedelta(days=1)))
    s.commit()
    client = _auth_client(app)

    inbox_p = {i["id"] for i in client.get("/api/inbox", headers=PROD).json()["items"]}
    inbox_s = {i["id"] for i in client.get("/api/inbox", headers=STG).json()["items"]}
    # App-wide alerts follow the app's own env (prod); alerts on unknown components show in
    # the install's default env (prod here) so nothing is lost.
    assert inbox_p == {"a-prod", "a-app", "a-unknown"}
    assert inbox_s == {"a-stg"}

    probs_s = {p["id"] for p in client.get("/api/problems", headers=STG).json()["problems"]}
    assert probs_s == {"p-stg"}
    assert client.get("/api/problems/p-prod/evidence", headers=STG).status_code == 404

    chg_s = {c["number"] for c in client.get("/api/changes", headers=STG).json()["changes"]}
    chg_p = {c["number"] for c in client.get("/api/changes", headers=PROD).json()["changes"]}
    assert chg_s == {"CHG-S"} and chg_p == {"CHG-P"}


def test_host_of_the_other_env_is_refused(tmp_path, monkeypatch):
    client = _auth_client(_app(tmp_path, monkeypatch))
    r = client.get("/api/hosts/jnk-ctl-01", headers=STG)
    assert r.status_code == 404 and "other environment" in r.json()["detail"]
    hosts_s = {h["host"] for h in client.get("/api/hosts", headers=STG).json()["hosts"]}
    assert "jnk-stg-ctl-01" in hosts_s and "jnk-ctl-01" not in hosts_s


def test_status_metrics_are_filtered_by_component(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    status = [
        Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins", "sentinel_component": "jenkins/controller-1"}, value=2.0, at=now),
        Sample(name="sentinel_component_status", labels={"sentinel_app": "jenkins", "sentinel_component": "jenkins/stg-controller"}, value=0.0, at=now),
    ]
    client = _auth_client(_app(tmp_path, monkeypatch, StubMetrics(range_map={"sentinel_component_status": status})))
    stg = next(a for a in client.get("/api/management", headers=STG).json()["apps"] if a["app"] == "jenkins")
    prod = next(a for a in client.get("/api/management", headers=PROD).json()["apps"] if a["app"] == "jenkins")
    assert stg["availability_pct"] == 100.0
    assert prod["availability_pct"] == 0.0


def test_metrics_explorer_sends_env_filters(tmp_path, monkeypatch):
    class Recording(StubMetrics):
        def __init__(self):
            super().__init__()
            self.filters = None

        def range(self, promql, start, end, step_seconds=60, extra_filters=None):
            self.filters = extra_filters
            return []

    rec = Recording()
    client = _auth_client(_app(tmp_path, monkeypatch, rec))
    client.get("/api/metrics/query", params={"q": "up"}, headers=STG)
    joined = " ".join(rec.filters)
    assert "jenkins/stg-controller" in joined and "jenkins/controller-1" not in joined


def test_series_filter_covers_hosts_apps_and_unknown_data():
    from sentinel.inventory.loader import InventoryStore
    from pathlib import Path

    store = InventoryStore(Path(__file__).parents[3] / "fixtures/inventory-example", default_env="prod")
    store.reload()
    stg = Scope.of(filter_inventory(store.everything, "staging", "prod"))
    prod = Scope.of(filter_inventory(store.everything, "prod", "prod"))
    f_stg, f_prod = " ".join(series_filter(stg)), " ".join(series_filter(prod))
    assert "jnk-stg-agent-01" in f_stg and "jnk-ctl-01" not in f_stg
    assert "!~" not in f_stg  # unknown series belong to the default env only
    assert "!~" in f_prod
    assert stg.has_host("jnk-stg-ctl-01") and not stg.has_host("jnk-ctl-01")
    assert prod.has_host("never-seen-host") and not stg.has_host("never-seen-host")


def test_log_queries_carry_the_env_components():
    where, params = build_where(LogQuery(start=datetime.now(timezone.utc), end=datetime.now(timezone.utc),
                                         components=["jenkins/stg-controller"]))
    assert "sentinel.component'] IN" in where
    assert params["scope_components"] == ["jenkins/stg-controller"]


def test_log_volume_and_facets_are_real(tmp_path, monkeypatch):
    seen = {}

    class Logs:
        def search(self, q):
            return []

        def volume(self, q, step):
            seen["volume"] = q
            return [(datetime(2026, 11, 30, 10, 0), 3), (datetime(2026, 11, 30, 10, 1), 5)]

        def facets(self, q, top=10):
            seen["facets"] = q
            return {"app": [("jenkins", 8)], "component": [], "host": [], "level": [("ERROR", 2)]}

    client = _auth_client(_app(tmp_path, monkeypatch, log_store=Logs()))
    vol = client.get("/api/logs/volume", headers=STG).json()
    assert [b["count"] for b in vol["buckets"]] == [3, 5]
    assert vol["buckets"][0]["at"].endswith("Z")
    fac = client.get("/api/logs/facets", params={"level": "ERROR"}, headers=STG).json()
    assert fac["app"] == [["jenkins", 8]]
    assert "jenkins/stg-controller" in seen["volume"].components
    assert "jenkins/controller-1" not in seen["facets"].components
    assert seen["facets"].min_level == "ERROR"


def test_worker_sees_the_whole_inventory(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    assert current_env.get() is None
    comps = app.state.inventory_store.current.components
    assert "jenkins/controller-1" in comps and "jenkins/stg-controller" in comps
