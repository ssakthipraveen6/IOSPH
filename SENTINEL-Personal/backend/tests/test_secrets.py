import httpx
import pytest

from sentinel.config import Settings
from sentinel.secrets import (
    SecretBackendUnavailable,
    SecretCache,
    SecretRef,
    build_secret_provider,
    get_secret,
    reset_secrets,
)
from sentinel.secrets.conjur import ConjurProvider
from sentinel.secrets.cyberark_ccp import CyberArkCcpProvider
from sentinel.secrets.env import EnvProvider


def test_ccp_request_and_parse():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"Content": "s3cr3t"})

    p = CyberArkCcpProvider(
        "https://ccp.local",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    val = p.fetch(SecretRef(app_id="SENTINEL", safe="S1", object="avi-ro"))
    assert val == "s3cr3t"
    assert seen[0] == {"AppID": "SENTINEL", "Safe": "S1", "Object": "avi-ro"}


def test_conjur_auth_then_fetch():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path.endswith("/authenticate"):
            return httpx.Response(200, text="conjur-token")
        return httpx.Response(200, text="db-pass")

    p = ConjurProvider(
        "https://conjur.local",
        account="corp",
        host_id="host/sentinel",
        api_key="api-key",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert p.fetch(SecretRef(app_id="SENTINEL", safe="S1", object="db/pass")) == "db-pass"
    assert any(c.endswith("/authenticate") for c in calls)


def test_env_provider_refused_in_prod(monkeypatch):
    monkeypatch.setenv("SENTINEL_SECRET_AVI_RO", "abc")
    p = EnvProvider(environment="prod")
    with pytest.raises(PermissionError):
        p.fetch(SecretRef(app_id="", safe="", object="avi-ro"))


def test_secret_cached_10_minutes():
    t = [0.0]
    fetches = [0]

    class FakeProv:
        def fetch(self, ref: SecretRef) -> str:
            fetches[0] += 1
            return "val"

    cache = SecretCache(FakeProv(), {"avi-ro": SecretRef("a", "s", "o")}, clock=lambda: t[0])
    assert cache.get("avi-ro") == "val"
    t[0] += 300
    assert cache.get("avi-ro") == "val"
    assert fetches[0] == 1
    t[0] += 301
    assert cache.get("avi-ro") == "val"
    assert fetches[0] == 2


def test_ccp_down_raises_backend_unavailable():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    p = CyberArkCcpProvider(
        "https://ccp.local",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(SecretBackendUnavailable):
        p.fetch(SecretRef("a", "s", "o"))


def test_build_secret_provider_picks_ccp(tmp_path):
    s = Settings(
        environment="prod",
        inventory_dir=tmp_path,
        secret_provider="ccp",
        ccp_url="https://ccp.corp.local",
        ccp_client_cert="",
        ccp_client_key="",
        ccp_ca_bundle="",
    )
    p = build_secret_provider(s)
    assert isinstance(p, CyberArkCcpProvider)


def test_get_secret_before_configure_raises():
    reset_secrets()
    with pytest.raises(RuntimeError, match="secrets not configured"):
        get_secret("avi-ro")


def test_create_app_audits_secret_fetch_once_per_hour(tmp_path, monkeypatch):
    from sqlalchemy import select
    from sentinel.audit import AuditEvent
    from sentinel.main import create_app

    monkeypatch.setenv("SENTINEL_SECRET_AVI_RO", "s1")
    app = create_app(
        Settings(
            environment="staging",
            inventory_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'sec.db'}",
            secret_provider="env",
        )
    )
    assert get_secret("avi-ro") == "s1"
    assert get_secret("avi-ro") == "s1"
    with app.state.session_factory() as s:
        fetches = [e for e in s.scalars(select(AuditEvent)).all() if e.action == "secret.fetch"]
        assert len(fetches) == 1
        assert fetches[0].target == "avi-ro"
