"""Final plan E2 (secret separation) and E4 (admins and managers sign in with SSO only)."""
from pathlib import Path

from fastapi.testclient import TestClient

from sentinel.auth.ldap import DirectoryUser
from sentinel.config import Settings
from sentinel.inventory.loader import InventoryStore
from sentinel.main import check_startup, create_app
from sentinel.setup_check import _secret_separation_gaps

ROOT = Path(__file__).parents[2]


class Dir:
    def authenticate(self, username: str, password: str) -> DirectoryUser:
        groups = {"adm": ["sentinel-admins"], "mgr": ["sentinel-managers"], "op": ["sentinel-operators"]}[username]
        return DirectoryUser(username=username, display_name=username, email="", groups=groups)


def _client(tmp_path, **kw) -> TestClient:
    s = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", **kw)
    return TestClient(create_app(s, directory=Dir()))


def test_admin_and_manager_refused_password_login_when_sso_required(tmp_path):
    c = _client(tmp_path, admin_requires_sso=True)
    for user in ("adm", "mgr"):
        r = c.post("/api/auth/login", json={"username": user, "password": "pw"})
        assert r.status_code == 403, user
        assert "SSO" in r.json()["error"]
    assert c.post("/api/auth/login", json={"username": "op", "password": "pw"}).status_code == 200


def test_password_login_for_admin_unchanged_by_default(tmp_path):
    c = _client(tmp_path)
    assert c.post("/api/auth/login", json={"username": "adm", "password": "pw"}).status_code == 200


def test_sso_required_without_sso_is_a_startup_problem():
    problems = check_startup(Settings(admin_requires_sso=True, sso_enabled=False))
    assert any("admin_requires_sso" in p for p in problems)
    ok = check_startup(Settings(admin_requires_sso=True, sso_enabled=True, sso_issuer="https://idp.corp", sso_client_id="sentinel"))
    assert not any("admin_requires_sso" in p for p in ok)


def test_fix_action_secret_must_not_be_a_monitoring_secret():
    store = InventoryStore(ROOT / "fixtures/inventory-example")
    store.reload()
    inv = store.current
    read_secret = next(c.secret for a in inv.apps.values() for c in a.components if c.secret)
    gaps = _secret_separation_gaps(inv, Settings(jenkins_token_secret=read_secret))
    assert len(gaps) == 1 and "read-only account" in gaps[0].what and gaps[0].area == "settings"
    assert _secret_separation_gaps(inv, Settings(jenkins_token_secret="jenkins-actions-token")) == []


def test_expiry_ladder_rules_one_per_step():
    from sentinel.jobs.registry import expiry_alert_rules

    rules = {r.id: r for r in expiry_alert_rules(Settings())}
    assert set(rules) == {"credential-expiry-30d", "credential-expiry-15d", "credential-expiry-7d", "credential-expiry-1d"}
    assert rules["credential-expiry-30d"].severity == "warning"
    assert all(rules[k].severity == "critical" for k in ("credential-expiry-15d", "credential-expiry-7d", "credential-expiry-1d"))
    assert "last_over_time(sentinel_credential_days_left[26h])" in rules["credential-expiry-7d"].query
    custom = {r.id for r in expiry_alert_rules(Settings(expiry_ladder_days=[45, 21, 3]))}
    assert custom == {"credential-expiry-21d", "credential-expiry-3d"}


def test_expiry_rule_fires_once_per_step_through_the_engine():
    """Days left 20 -> the 30-day rule fires; 6 -> 15 and 7 fire too; nothing fires twice."""
    from datetime import datetime, timedelta, timezone

    from sentinel.alerts.engine import AlertEngine
    from sentinel.jobs.registry import expiry_alert_rules
    from sentinel.stores.metrics import Sample

    days = [20.0]

    class M:
        def instant(self, q, extra_filters=None, time=None):
            return [Sample({"sentinel_app": "jenkins", "credential": "web-cert"}, days[0], datetime.now(timezone.utc), "x")]

        def range(self, *a, **k):
            return []

    eng = AlertEngine(expiry_alert_rules(Settings()), M())
    t = datetime(2026, 12, 20, tzinfo=timezone.utc)

    def firing() -> list[str]:
        return sorted(a.rule_id for a in eng.firing_alerts())

    eng.tick(t)
    assert firing() == ["credential-expiry-30d"]
    days[0] = 6.0
    eng.tick(t + timedelta(minutes=1))
    assert firing() == ["credential-expiry-15d", "credential-expiry-30d", "credential-expiry-7d"]
    days[0] = 400.0  # renewed
    for i in range(2, 12):
        eng.tick(t + timedelta(minutes=i))
    assert firing() == []
