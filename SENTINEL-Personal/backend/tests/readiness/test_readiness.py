"""Data readiness: each data source is flowing, or the reason it is not."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app
from sentinel.readiness import SOURCES, Evidence, evaluate, gather_evidence, render_text, summary, views_map
from sentinel.stores.metrics import Sample, StoreUnavailable

ROOT = Path(__file__).parents[3]
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def _inv():
    return InventoryStore(ROOT / "fixtures/inventory-demo", default_env="stg_demo").reload().inventory


def _settings(**kw):
    base = dict(
        environment="staging", avi_url="https://avi.corp", servicenow_url="https://sn.corp",
        ingest_vip="https://ingest.corp:4318", clickhouse_nodes=["https://ch1:8443"], ldap_url="ldaps://ldap.corp:636",
        smtp_host="relay.corp", ai_base_url="https://ai.corp/v1", _env_file=None,
    )
    base.update(kw)
    return Settings(**base)


class _Switches:
    def __init__(self, off=()):
        self.off = set(off)

    def is_on(self, kind, key):
        return (kind, key) not in self.off


def _by(states, source, app=None):
    return next(s for s in states if s.source == source and (app is None or s.app == app))


def test_each_state():
    inv = _inv()
    app = sorted(a for a, f in inv.apps.items() if any(c.kind == "url" for c in f.components))[0]
    ev = Evidence(newest={
        ("url_up", app): (NOW - timedelta(seconds=30)).timestamp(),
        ("pack_up", app): (NOW - timedelta(hours=2)).timestamp(),
    })
    ev.errors[("pack_up", app)] = "auth"
    states = evaluate(_settings(), inv, ev, switches=_Switches(off={("collector", "postgres")}), now=NOW)
    assert _by(states, "url_checks", app).state == "ok"
    assert _by(states, "packs", app).state == "error" and "auth" in _by(states, "packs", app).reason
    assert all(s.state == "off" for s in states if s.source == "databases")
    assert _by(states, "host_agents").state == "no_data"
    assert _by(states, "servicenow").state == "ok"

    states = evaluate(_settings(avi_url=""), inv, ev, now=NOW)
    avi = [s for s in states if s.source == "avi"]
    assert avi and all(s.state == "not_configured" and "SENTINEL_AVI_URL" in s.reason for s in avi)

    stale = Evidence(newest={("url_up", app): (NOW - timedelta(minutes=10)).timestamp()})
    assert _by(evaluate(_settings(), inv, stale, now=NOW), "url_checks", app).state == "stale"


def test_secret_missing_only_explains_missing_data():
    inv = _inv()

    def fetch(name):
        raise KeyError(name)

    states = evaluate(_settings(), inv, Evidence(), fetch_secret=fetch, now=NOW)
    avi = [s for s in states if s.source == "avi"]
    assert avi and all(s.state == "secret_missing" for s in avi)


def test_demo_marks_everything_ok_and_summary_picks_worst():
    inv = _inv()
    states = evaluate(_settings(), inv, Evidence(), demo=True, now=NOW)
    assert states and all(s.state == "ok" and s.demo for s in states)
    states = evaluate(_settings(avi_url=""), inv, Evidence(), now=NOW)
    summ = summary(states)
    assert summ["views"]["network-edge"]["state"] == "not_configured"
    assert "need attention" in render_text(states)


def test_evidence_reads_newest_sample_and_tolerates_store_down():
    class M:
        def __init__(self):
            self.queries = []

        def instant(self, q):
            self.queries.append(q)
            if "tlast_over_time" in q:
                return [Sample({"__name__": "url_up", "sentinel_app": "jenkins"}, NOW.timestamp(), NOW)]
            if "pack_up_reason" in q:
                return [Sample({"sentinel_app": "jenkins", "reason": "timeout"}, 1.0, NOW)]
            return []

    ev = gather_evidence(M(), now=NOW)
    assert ev.newest[("url_up", "jenkins")] == NOW.timestamp()
    assert ev.errors[("pack_up", "jenkins")] == "timeout"

    class Down:
        def instant(self, q):
            raise StoreUnavailable("down")

    assert gather_evidence(Down(), now=NOW).store_down


def test_every_menu_view_names_its_sources():
    nav = (ROOT / "frontend/src/shell/nav.ts").read_text(encoding="utf-8")
    ids = set(re.findall(r'id: "([a-z-]+)"', nav))
    no_data_views = {"favorites", "features", "settings", "fix-actions", "platform-health", "readiness"}
    missing = sorted(ids - no_data_views - set(views_map()))
    assert missing == [], f"views with no data source in readiness.SOURCES: {missing}"
    assert len({s.id for s in SOURCES}) == len(SOURCES)


class _FakeDir:
    def authenticate(self, username, password):
        return DirectoryUser(username=username, display_name="Admin", email="", groups=["sentinel-admins"])


def test_api(tmp_path):
    class M:
        def instant(self, q, extra_filters=None):
            return []

        def instant_by_name(self, names, extra_filters=None):
            return {n: [] for n in names}

    settings = Settings(environment="staging", database_url=f"sqlite:///{tmp_path / 'r.db'}", inventory_dir=ROOT / "fixtures/inventory-example",
                        ui_dist_dir=tmp_path / "no-ui", api_metrics_push=False, _env_file=None)
    c = TestClient(create_app(settings=settings, directory=_FakeDir(), metrics=M()))
    c.post("/api/auth/login", json={"username": "admin", "password": "pw"})
    body = c.get("/api/readiness").json()
    assert body["sources"] and "views" in body["summary"] and "hosts" in body["views_map"]
    assert {s["state"] for s in body["sources"]} <= {"off", "not_configured", "secret_missing", "error", "no_data", "stale", "ok"}


def test_example_inventory_placeholders_are_reported_per_app():
    inv = InventoryStore(ROOT / "fixtures/inventory-example").reload().inventory
    url = [s for s in evaluate(_settings(), inv, Evidence(), now=NOW) if s.source == "url_checks"]
    assert url and all(s.state == "not_configured" and s.app in s.reason for s in url)
