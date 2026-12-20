"""Final plan C2: no data / stale / unreachable are down (code 2) and say why (down_kind)."""
from datetime import datetime, timedelta, timezone

from sentinel.health.evaluator import evaluate
from sentinel.health.rollup import ComponentState, app_status, fetch_down_kinds, refine_down
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.stores.metrics import Sample

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


class Metrics:
    def __init__(self, by_query):
        self.by_query = by_query
        self.queries = []

    def instant(self, q, time=None):
        self.queries.append(q)
        for key, val in self.by_query.items():
            if key == q or (key.startswith("~") and key[1:] in q):
                return val
        return []


class Writer:
    def __init__(self):
        self.samples = []

    def write(self, samples):
        self.samples.extend(samples)


def _inv():
    comps = [
        Component(id="s1", kind="server", name="S1", owner_group="dev", hosts=["h1"]),
        Component(id="s2", kind="server", name="S2", owner_group="dev", hosts=["h2"]),
        Component(id="url", kind="url", name="URL", owner_group="dev", hosts=["https://jenkins.corp.example"]),
        Component(id="url2", kind="url", name="URL2", owner_group="dev", hosts=["https://jenkins2.corp.example"]),
    ]
    app = AppFile(app="jenkins", name="Jenkins", owner_group="dev", snow_ci="CI-1", components=comps)
    return Inventory(apps={"jenkins": app}, components={f"jenkins/{c.id}": c for c in comps})


def _s(cid, v, **labels):
    return Sample({"sentinel_component": cid, **labels}, v, NOW)


def test_evaluator_stale_unreachable_nodata_and_http_error():
    m = Metrics({
        "url_up": [_s("jenkins/url", 0.0), _s("jenkins/url2", 0.0)],
        "url_up_reason": [_s("jenkins/url", 1.0, reason="refused"), _s("jenkins/url2", 1.0, reason="http_error")],
        # s1 last sent data 20 minutes ago; s2 never.
        "~tlast_over_time": [_s("jenkins/s1", (NOW - timedelta(minutes=20)).timestamp())],
    })
    w = Writer()
    st = evaluate(_inv(), m, NOW, writer=w)
    assert (st["jenkins/s1"].status, st["jenkins/s1"].down_kind) == ("critical", "stale")
    assert "20 min ago" in st["jenkins/s1"].reason
    assert (st["jenkins/s2"].status, st["jenkins/s2"].down_kind) == ("no_data", "no_data")
    assert (st["jenkins/url"].status, st["jenkins/url"].down_kind) == ("critical", "unreachable")
    assert (st["jenkins/url2"].status, st["jenkins/url2"].down_kind) == ("critical", None)  # server answered
    code = {s.labels["sentinel_component"]: s.value for s in w.samples if s.name == "sentinel_component_status"}
    kind = {s.labels["sentinel_component"]: s.value for s in w.samples if s.name == "sentinel_component_down_kind"}
    # Every down kind is still code 2 (downtime in SLOs and reports, Praveen 20 Dec).
    assert code == {"jenkins/s1": 2.0, "jenkins/s2": 2.0, "jenkins/url": 2.0, "jenkins/url2": 2.0}
    assert kind == {"jenkins/s1": 2.0, "jenkins/s2": 1.0, "jenkins/url": 3.0, "jenkins/url2": 0.0}
    assert sum(1 for q in m.queries if "tlast_over_time" in q) == 1


def test_old_data_beyond_a_day_is_no_data_and_fresh_is_healthy():
    m = Metrics({
        "disk_used_pct": [_s("jenkins/s2", 40.0)],
        "~tlast_over_time": [_s("jenkins/s1", (NOW - timedelta(days=3)).timestamp())],
    })
    st = evaluate(_inv(), m, NOW)
    assert st["jenkins/s1"].down_kind == "no_data"
    assert st["jenkins/s2"].status == "healthy" and st["jenkins/s2"].down_kind is None


def test_read_side_keeps_critical_and_adds_reason():
    raw = {
        "jenkins/s1": ComponentState("jenkins/s1", "critical", NOW),
        "jenkins/s2": ComponentState("jenkins/s2", "healthy", NOW),
    }
    out = refine_down(raw, [_s("jenkins/s1", 2.0), _s("jenkins/s2", 3.0)])
    assert out["jenkins/s1"].status == "critical" and out["jenkins/s1"].down_kind == "stale"
    assert out["jenkins/s1"].reason == "Data stopped arriving"
    assert out["jenkins/s2"].down_kind is None  # only code-2 states are refined
    assert app_status("jenkins", out, _inv()).status == "critical"


def test_fetch_down_kinds_only_asks_when_something_is_critical():
    m = Metrics({"max by (sentinel_component) (sentinel_component_down_kind)": [_s("jenkins/s1", 3.0)]})
    healthy = {"jenkins/s1": ComponentState("jenkins/s1", "healthy", NOW)}
    assert fetch_down_kinds(m, healthy) == healthy and m.queries == []
    crit = {"jenkins/s1": ComponentState("jenkins/s1", "critical", NOW)}
    assert fetch_down_kinds(m, crit)["jenkins/s1"].down_kind == "unreachable"

    class Broken:
        def instant(self, q, time=None):
            raise RuntimeError("down")

    assert fetch_down_kinds(Broken(), crit)["jenkins/s1"].status == "critical"
