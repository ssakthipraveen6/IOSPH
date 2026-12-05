"""SSO sign-in (OpenID Connect code flow with PKCE) against a fake identity provider."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
import httpx

from sentinel.auth.session import SESSION_COOKIE, sign_session
from sentinel.auth.sso import OidcClient, group_name, username_from
from sentinel.config import Settings
from sentinel.main import create_app

from tests.auth.test_auth_api import FakeDirectory

ISSUER = "https://idp.corp.local/adfs"
CLIENT_ID = "sentinel-ui"


def _jwt(claims: dict) -> str:
    def enc(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'RS256', 'typ': 'JWT'})}.{enc(claims)}.c2ln"


class FakeIdp:
    def __init__(self, **overrides):
        self.nonce = None
        self.verifier = None
        self.challenge = None
        self.claims = {"iss": ISSUER, "aud": CLIENT_ID, "upn": "jdoe@corp.local", "name": "Jane Doe",
                       "groups": ["CN=sentinel-admins,OU=Groups,DC=corp,DC=local", "other"]}
        self.claims.update(overrides)
        self.userinfo: dict = {}
        self.token_form: dict = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={
                "issuer": ISSUER,
                "authorization_endpoint": f"{ISSUER}/oauth2/authorize",
                "token_endpoint": f"{ISSUER}/oauth2/token",
                "userinfo_endpoint": f"{ISSUER}/userinfo",
            })
        if path.endswith("/oauth2/token"):
            self.token_form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            claims = {"exp": time.time() + 300, "nonce": self.nonce, **self.claims}
            return httpx.Response(200, json={"id_token": _jwt(claims), "access_token": "at-1"})
        if path.endswith("/userinfo"):
            return httpx.Response(200, json=self.userinfo)
        return httpx.Response(404)


def make(tmp_path, idp: FakeIdp, **settings_kw) -> TestClient:
    kw = dict(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
              session_secret="test-secret-key-at-least-32-chars-long", sso_enabled=True,
              sso_issuer=ISSUER, sso_client_id=CLIENT_ID, sso_username_claim="upn")
    kw.update(settings_kw)
    settings = Settings(**kw)
    directory = FakeDirectory()
    app = create_app(settings, directory=directory)
    app.state.sso = OidcClient(settings, "client-secret", http=httpx.Client(transport=httpx.MockTransport(idp.handler)))
    c = TestClient(app)
    c.directory = directory  # type: ignore[attr-defined]
    return c


def _start(c: TestClient, idp: FakeIdp, next_path: str = "/apps") -> dict:
    r = c.get("/api/auth/sso/start", params={"next": next_path}, follow_redirects=False)
    assert r.status_code == 302
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    idp.nonce = q["nonce"]
    idp.challenge = q["code_challenge"]
    return q


def test_methods_say_whether_sso_is_on(tmp_path):
    off = TestClient(create_app(Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:",
                                         session_secret="x" * 32), directory=FakeDirectory()))
    assert off.get("/api/auth/methods").json() == {"password": True, "sso": {"enabled": False, "label": None}}
    on = make(tmp_path, FakeIdp())
    assert on.get("/api/auth/methods").json()["sso"] == {"enabled": True, "label": "Sign in with SSO"}


def test_sso_sign_in_maps_ad_groups_to_roles(tmp_path):
    idp = FakeIdp()
    c = make(tmp_path, idp)
    q = _start(c, idp)
    assert q["client_id"] == CLIENT_ID and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"].endswith("/api/auth/sso/callback")

    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/apps"
    # PKCE: the verifier sent to the token endpoint matches the challenge in the browser redirect.
    verifier = idp.token_form["code_verifier"]
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert digest == idp.challenge
    assert idp.token_form["client_secret"] == "client-secret"

    me = c.get("/api/auth/me").json()["user"]
    assert me == {"username": "jdoe", "display_name": "Jane Doe", "role": "admin", "environments": me["environments"]}


def test_wrong_nonce_is_refused(tmp_path):
    idp = FakeIdp()
    c = make(tmp_path, idp)
    q = _start(c, idp)
    idp.nonce = "someone-else"
    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith("/?sso_error=")
    assert c.get("/api/auth/me").status_code == 401


def test_state_must_match_this_browser(tmp_path):
    idp = FakeIdp()
    c = make(tmp_path, idp)
    _start(c, idp)
    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": "forged"}, follow_redirects=False)
    assert "sso_error" in r.headers["location"]


def test_token_for_another_app_or_expired_is_refused(tmp_path):
    for bad in ({"aud": "other-app"}, {"iss": "https://evil"}, {"exp": time.time() - 3600}):
        idp = FakeIdp(**bad)
        c = make(tmp_path, idp)
        q = _start(c, idp)
        r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
        assert "sso_error" in r.headers["location"], bad


def test_user_in_no_sentinel_group_is_refused(tmp_path):
    idp = FakeIdp(groups=["other-team"])
    c = make(tmp_path, idp)
    q = _start(c, idp)
    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "not%20in%20a%20SENTINEL%20group" in r.headers["location"]


def test_groups_from_userinfo_when_not_in_token(tmp_path):
    idp = FakeIdp(groups=None)
    del idp.claims["groups"]
    idp.userinfo = {"groups": ["sentinel-operators"]}
    c = make(tmp_path, idp)
    q = _start(c, idp)
    c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert c.get("/api/auth/me").json()["user"]["role"] == "operator"


def test_group_overage_gives_a_clear_message(tmp_path):
    idp = FakeIdp(_claim_names={"groups": "src1"})
    del idp.claims["groups"]
    c = make(tmp_path, idp)
    q = _start(c, idp)
    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "too%20many%20groups" in r.headers["location"]


def test_next_cannot_leave_sentinel(tmp_path):
    idp = FakeIdp()
    c = make(tmp_path, idp)
    q = _start(c, idp, next_path="//evil.example/x")
    r = c.get("/api/auth/sso/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_start_is_404_when_sso_off(tmp_path):
    c = make(tmp_path, FakeIdp(), sso_enabled=False)
    assert c.get("/api/auth/sso/start", follow_redirects=False).status_code == 404


def test_hourly_recheck_of_sso_session_follows_setting(tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    payload = {"username": "jdoe", "display_name": "Jane", "role": "admin", "environments": ["staging"],
               "checked_at": old, "via": "sso"}
    for recheck, expected in ((True, 401), (False, 200)):
        c = make(tmp_path, FakeIdp(), sso_ldap_recheck=recheck)
        c.cookies.set(SESSION_COOKIE, sign_session(payload, "test-secret-key-at-least-32-chars-long"))
        # FakeDirectory knows no 'jdoe', so an AD re-check finds no SENTINEL group.
        assert c.get("/api/auth/me").status_code == expected


def test_name_helpers():
    assert group_name("CN=sentinel-admins,OU=G,DC=corp") == "sentinel-admins"
    assert group_name("sentinel-viewers") == "sentinel-viewers"
    assert username_from("jdoe@corp.local") == "jdoe"
    assert username_from("CORP\\jdoe") == "jdoe"
