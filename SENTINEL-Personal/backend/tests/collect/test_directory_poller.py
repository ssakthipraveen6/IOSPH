"""Tests for Plan 9 Task 9: LDAP and SSO monitoring."""
import base64
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import httpx

from sentinel.alerts.engine import Alert
from sentinel.collect.pollers.directory import check_ldap, check_sso
from sentinel.correlate.engine import correlate
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory
from sentinel.inventory.models import AppFile, Component
from sentinel.inventory.shared import SharedItem


def _now() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def _make_self_signed_cert_b64(days_valid: int) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = _now()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp.example.internal")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days_valid))
        .sign(key, hashes.SHA256())
    )
    der = cert.public_bytes(serialization.Encoding.DER)
    return base64.b64encode(der).decode("ascii")


def test_ldap_check_with_fake_connection_and_auth_failure():
    item = SharedItem(id="corp-ldap", kind="ldap", name="Corp LDAP", owner_group="iam", snow_ci="CI-LDAP")

    class _FakeConnOk:
        def bind(self):
            return True

        def search(self, search_base, search_filter, search_scope=None):
            return True

        def unbind(self):
            pass

    samples = check_ldap(
        item,
        host="ldap.example.internal",
        port=636,
        bind_dn="cn=ro,dc=corp",
        bind_pw="pw",
        base_dn="dc=corp",
        now=_now(),
        conn_factory=lambda *a, **kw: _FakeConnOk(),
    )
    names = {s.name for s in samples}
    assert "sentinel_ldap_up" in names
    assert "sentinel_ldap_connect_ms" in names
    assert "sentinel_ldap_bind_ms" in names
    assert "sentinel_ldap_search_ms" in names

    class _FakeConnBadAuth:
        result = {"description": "invalidCredentials"}

        def bind(self):
            return False

        def unbind(self):
            pass

    bad_samples = check_ldap(
        item,
        host="ldap.example.internal",
        port=636,
        bind_dn="cn=ro,dc=corp",
        bind_pw="bad",
        base_dn="dc=corp",
        now=_now(),
        conn_factory=lambda *a, **kw: _FakeConnBadAuth(),
    )
    up_sample = next(s for s in bad_samples if s.name == "sentinel_ldap_up")
    assert up_sample.value == 0.0
    assert up_sample.labels.get("state") == "auth_failed"


def test_sso_metadata_parses_saml_cert_days():
    item = SharedItem(id="corp-sso", kind="sso", name="Corp SSO", owner_group="iam", snow_ci="CI-SSO")
    b64 = _make_self_signed_cert_b64(days_valid=18)
    xml_body = (
        '<?xml version="1.0"?>'
        '<EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata">'
        '<IDPSSODescriptor><KeyDescriptor><KeyInfo xmlns="http://www.w3.org/2000/09/xmldsig#">'
        f"<X509Data><X509Certificate>{b64}</X509Certificate></X509Data>"
        "</KeyInfo></KeyDescriptor></IDPSSODescriptor></EntityDescriptor>"
    )
    http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=xml_body)))
    samples = check_sso(item, "https://sso.example.internal/metadata.xml", http, _now())
    by_name = {s.name: s for s in samples}
    assert by_name["sentinel_sso_up"].value == 1.0
    assert 17 <= by_name["sentinel_sso_cert_days_left"].value <= 19


def test_ldap_shared_cause_correlation():
    now = _now()
    inv = Inventory(
        apps={
            "jenkins": AppFile(app="jenkins", name="Jenkins", owner_group="devops", snow_ci="CI-JNK", shared=["corp-ldap"], components=[Component(id="url", kind="url", name="UI", owner_group="devops")]),
            "bitbucket": AppFile(app="bitbucket", name="Bitbucket", owner_group="devops", snow_ci="CI-BB", shared=["corp-ldap"], components=[Component(id="url", kind="url", name="UI", owner_group="devops")]),
        },
        shared={"corp-ldap": SharedItem(id="corp-ldap", kind="ldap", name="Corp LDAP", owner_group="iam", snow_ci="CI-LDAP")},
    )
    inv.components["jenkins/url"] = inv.apps["jenkins"].components[0]
    inv.components["bitbucket/url"] = inv.apps["bitbucket"].components[0]

    probs = correlate(
        [
            Alert(id="a1", rule_id="r1", component_id="jenkins/url", started_at=now, ended_at=None, severity="critical"),
            Alert(id="a2", rule_id="r2", component_id="bitbucket/url", started_at=now, ended_at=None, severity="critical"),
        ],
        DependencyGraph(inv),
        [],
        now,
        inventory=inv,
        ldap_slow_shared={"corp-ldap"},
    )
    assert probs[0].root == "shared/corp-ldap"


# --- Review 4 item 11: each directory on its own host, switches, SSO, alert rules ---

def _dir_ctx(shared_items, admin=None):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from sentinel.inventory.loader import Inventory
    from sentinel.switches import Switches

    inv = Inventory(apps={}, components={}, shared={i.id: i for i in shared_items})
    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    written = []

    class W:
        def write(self, s):
            written.extend(s)

    ctx = SimpleNamespace(
        inventory_store=SimpleNamespace(current=inv), now=now, writer=W(), settings=__import__("sentinel.config", fromlist=["Settings"]).Settings(ldap_bind_dn=""),
        state={"switches": Switches(None, admin or {}, inv, now)}, make_http=lambda: None,
    )
    return ctx, written


def test_each_ldap_item_is_checked_on_its_own_host(monkeypatch):
    from sentinel.inventory.shared import SharedItem
    from sentinel.jobs import estate_jobs as registry

    seen = []
    monkeypatch.setattr(registry, "get_secret", lambda name: "pw")
    import sentinel.collect.pollers.directory as d

    monkeypatch.setattr(d, "check_ldap", lambda item, host, port, *a, **k: seen.append((item.id, host, port)) or [])
    a = SharedItem(id="ad-emea", kind="ldap", name="AD EMEA", owner_group="iam", snow_ci="X", host="dc1.emea", bind_dn="cn=m")
    b = SharedItem(id="ad-apac", kind="ldap", name="AD APAC", owner_group="iam", snow_ci="Y", host="dc1.apac", port=3269, bind_dn="cn=m")
    ctx, _ = _dir_ctx([a, b])
    registry._poll_directory(ctx)
    assert sorted(seen) == [("ad-apac", "dc1.apac", 3269), ("ad-emea", "dc1.emea", 636)]


def test_switched_off_shared_item_is_not_polled(monkeypatch):
    from sentinel.inventory.shared import SharedItem
    from sentinel.jobs import estate_jobs as registry
    from sentinel.switches import SwitchState
    import sentinel.collect.pollers.directory as d

    seen = []
    monkeypatch.setattr(registry, "get_secret", lambda name: "pw")
    monkeypatch.setattr(d, "check_ldap", lambda item, *a, **k: seen.append(item.id) or [])
    a = SharedItem(id="ad-emea", kind="ldap", name="AD", owner_group="iam", snow_ci="X", host="dc1", bind_dn="cn=m")
    ctx, _ = _dir_ctx([a], admin={"shared:ad-emea": SwitchState(on=False, source="admin")})
    registry._poll_directory(ctx)
    assert seen == []


def test_missing_host_or_secret_is_not_reported_as_down(monkeypatch):
    from sentinel.inventory.shared import SharedItem
    from sentinel.jobs import estate_jobs as registry

    def no_secret(name):
        raise KeyError(name)

    monkeypatch.setattr(registry, "get_secret", no_secret)
    a = SharedItem(id="ad-1", kind="ldap", name="AD", owner_group="iam", snow_ci="X")
    b = SharedItem(id="ad-2", kind="ldap", name="AD", owner_group="iam", snow_ci="X", host="dc", bind_dn="cn=m")
    c = SharedItem(id="sso-1", kind="sso", name="SSO", owner_group="iam", snow_ci="X")
    ctx, written = _dir_ctx([a, b, c])
    registry._poll_directory(ctx)
    assert {s.name for s in written} == {"sentinel_shared_check_not_ready"}
    assert {s.labels["state"] for s in written} == {"not_configured", "secret_unavailable"}


def test_oidc_token_timing_keeps_no_token():
    from datetime import datetime, timezone

    import httpx

    from sentinel.collect.pollers.directory import check_oidc_token
    from sentinel.inventory.shared import SharedItem

    def handler(req):
        assert req.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json={"access_token": "secret-token-value", "expires_in": 300})

    item = SharedItem(id="sso", kind="sso", name="SSO", owner_group="iam", snow_ci="X")
    out = check_oidc_token(item, "https://idp/token", "cid", "csecret", httpx.Client(transport=httpx.MockTransport(handler)),
                           datetime.now(timezone.utc))
    assert {s.name for s in out} == {"sentinel_oidc_token_ok", "sentinel_oidc_token_ms"}
    assert next(s for s in out if s.name == "sentinel_oidc_token_ok").value == 1.0
    assert "secret-token-value" not in repr([s.__dict__ for s in out])


def test_directory_alert_rules_cover_saml_cert_and_ldap_down():
    from sentinel.collect.pollers.directory import directory_alert_rules
    from sentinel.inventory.shared import SharedItem

    rules = {r.id: r for r in directory_alert_rules({
        "corp-ldap": SharedItem(id="corp-ldap", kind="ldap", name="AD", owner_group="iam", snow_ci="X"),
        "corp-sso": SharedItem(id="corp-sso", kind="sso", name="SSO", owner_group="iam", snow_ci="X"),
    })}
    assert rules["shared_corp-ldap_ldap_down"].for_s == 120
    assert rules["shared_corp-sso_saml_cert_30d"].threshold == 30 and rules["shared_corp-sso_saml_cert_30d"].severity == "warning"
    assert rules["shared_corp-sso_saml_cert_7d"].threshold == 7 and rules["shared_corp-sso_saml_cert_7d"].severity == "critical"
    assert 'shared_id="corp-sso"' in rules["shared_corp-sso_saml_cert_7d"].query
