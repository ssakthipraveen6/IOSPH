from datetime import datetime, timezone
import httpx
from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.envscope import combine_selectors
from sentinel.inventory.loader import InventoryStore
from sentinel.main import create_app
from sentinel.stores.metrics import MetricsClient, Sample, Series
from tests.inventory.conftest import write_app


class _FakeDir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        return DirectoryUser(username=username, display_name=username, email="", groups=["sentinel-viewers"])


class _CountingMetrics:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def instant(self, query: str, extra_filters=None) -> list[Sample]:
        self.calls.append(("instant", query))
        return []

    def instant_by_name(self, names: list[str], extra_filters=None) -> dict[str, list[Sample]]:
        self.calls.append(("instant_by_name", "|".join(names)))
        return {n: [] for n in names}

    def range(self, query: str, start: datetime, end: datetime, step_seconds: int, extra_filters=None) -> list[Series]:
        self.calls.append(("range", query))
        return []


def _make_client(tmp_path, metrics):
    write_app(
        tmp_path,
        "jenkins",
        extra_components=[
            {"id": "c1", "kind": "server", "name": "C1", "owner_group": "dev", "hosts": ["jnk-01"]},
            {"id": "db1", "kind": "database", "name": "DB1", "owner_group": "dev"},
            {"id": "vip1", "kind": "avi_vs", "name": "VIP1", "owner_group": "dev"},
            {"id": "nas1", "kind": "nas_share", "name": "NAS1", "owner_group": "dev"},
            {"id": "k8s1", "kind": "k8s_cluster", "name": "K8S1", "owner_group": "dev"},
            {"id": "url1", "kind": "url", "name": "URL1", "owner_group": "dev", "url": "https://example.com"},
        ],
    )
    settings = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'qc.db'}",
        api_metrics_push=False,
    )
    c = TestClient(create_app(settings=settings, directory=_FakeDir(), metrics=metrics))
    c.post("/api/auth/login", json={"username": "v", "password": "pw"})
    return c


def test_endpoint_query_counts_and_shapes(tmp_path):
    m = _CountingMetrics()
    c = _make_client(tmp_path, m)

    m.calls.clear()
    r = c.get("/api/avi-nas").json()
    assert {"virtual_services", "nas_shares", "degraded"} <= set(r.keys())
    assert len(m.calls) == 2

    m.calls.clear()
    r = c.get("/api/platform").json()
    assert {"victoria_nodes", "clickhouse_nodes", "metrics_query_ok", "postgres_up", "jobs", "breakers", "backups"} <= set(r.keys())
    # One call for the job/breaker/backup metrics, one combined call (MetricsQL union) for
    # the gateway self-metrics and the per-app series budget (final plan C1/C3).
    assert len(m.calls) == 2

    m.calls.clear()
    r = c.get("/api/databases").json()
    assert "databases" in r
    assert len(m.calls) == 2

    m.calls.clear()
    r = c.get("/api/apps/jenkins").json()
    assert {"app", "name", "status", "golden_signals", "components"} <= set(r.keys())

    m.calls.clear()
    r = c.get("/api/kubernetes").json()
    assert "clusters" in r
    assert len(m.calls) == 2

    m.calls.clear()
    r = c.get("/api/checks").json()
    assert "checks" in r
    assert 3 <= len(m.calls) <= 4

    m.calls.clear()
    r = c.get("/api/capacity").json()
    assert {"horizon_days", "items"} <= set(r.keys())
    # One read per metric, plus one straight from host metrics while *_used_pct has no history.
    assert 3 <= len(m.calls) <= 6

    m.calls.clear()
    r = c.get("/api/estate").json()
    assert {"apps", "totals"} <= set(r.keys())
    assert len(m.calls) == 1

    m.calls.clear()
    r = c.get("/api/hosts").json()
    assert "hosts" in r
    assert len(m.calls) == 4
    assert all("by (" in q for _, q in m.calls)


def test_combine_selectors_and_series_filter_single_arg():
    combined = combine_selectors(['{host_name="a"}', '{host_name="b", os="linux"}'])
    assert combined == '{host_name="a" or host_name="b", os="linux"}'

    seen_bodies: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_bodies.append(req.content.decode("utf-8"))
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    mc = MetricsClient("http://vm", http=httpx.Client(transport=httpx.MockTransport(handler)))
    mc.instant("up", extra_filters=['{host_name="a"}', '{host_name="b"}'])
    assert len(seen_bodies) == 1
    assert seen_bodies[0].count("extra_filters") == 1


def test_inventory_rejects_lookaround_pattern(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    (apps_dir / "bad.yaml").write_text(
        """
schema: 2
app: badapp
name: Bad App
owner_group: devops
snow_ci: CI-BAD
log_patterns:
  p1:
    match: "foo(?=bar)"
""",
        encoding="utf-8",
    )
    res = InventoryStore(tmp_path).reload()
    assert any("lookarounds" in e.message for e in res.errors)
