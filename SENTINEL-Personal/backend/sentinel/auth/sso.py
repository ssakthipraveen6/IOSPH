"""Single sign-on with OpenID Connect: authorization code flow with PKCE.

The ID token comes straight from the token endpoint over verified TLS, so its issuer is
trusted from TLS as OpenID Connect Core 1.0 section 3.1.3.7 step 6 allows; the claims are
still checked (issuer, audience, expiry, nonce). Groups come from ``sso_groups_claim`` in
the ID token, else from the userinfo endpoint, and map to roles like AD groups.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from sentinel.config import Settings
from sentinel.net import make_client

CALLBACK_PATH = "/api/auth/sso/callback"
_DISCOVERY_TTL_S = 3600.0
_CLOCK_SKEW_S = 120


class SsoError(Exception):
    """Sign-in through the identity provider failed; the message is shown on the login page."""


@dataclass
class SsoUser:
    username: str
    display_name: str
    groups: list[str]


@dataclass
class SsoStart:
    url: str
    state: str
    nonce: str
    verifier: str


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt_claims(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise SsoError("The identity provider sent an ID token that is not a JWT.")
    pad = "=" * (-len(parts[1]) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(parts[1] + pad))
    except (ValueError, json.JSONDecodeError) as exc:
        raise SsoError("The identity provider sent an unreadable ID token.") from exc


def group_name(value: str) -> str:
    """An AD group as SENTINEL maps it: 'CN=sentinel-admins,OU=..' -> 'sentinel-admins'."""
    v = str(value).strip()
    if v[:3].upper() == "CN=":
        return v[3:].split(",", 1)[0]
    return v


def username_from(claim: str) -> str:
    """'jdoe@corp.local' or 'CORP\\jdoe' -> 'jdoe' (the AD account name)."""
    name = claim.split("\\")[-1]
    return name.split("@", 1)[0]


class OidcClient:
    def __init__(self, settings: Settings, client_secret: str | None, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client_secret = client_secret or None
        self._http = http or make_client(settings, timeout=10.0)
        self._discovery: dict[str, Any] | None = None
        self._discovery_at = 0.0

    @property
    def redirect_uri(self) -> str:
        return self.settings.public_url.rstrip("/") + CALLBACK_PATH

    def discovery(self) -> dict[str, Any]:
        if self._discovery is not None and time.monotonic() - self._discovery_at < _DISCOVERY_TTL_S:
            return self._discovery
        url = self.settings.sso_issuer.rstrip("/") + "/.well-known/openid-configuration"
        try:
            resp = self._http.get(url)
            resp.raise_for_status()
            doc = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SsoError("The identity provider cannot be reached.") from exc
        for key in ("issuer", "authorization_endpoint", "token_endpoint"):
            if not doc.get(key):
                raise SsoError(f"The identity provider's discovery document has no {key}.")
        self._discovery, self._discovery_at = doc, time.monotonic()
        return doc

    def start(self) -> SsoStart:
        disc = self.discovery()
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
        query = urlencode({
            "response_type": "code",
            "client_id": self.settings.sso_client_id,
            "redirect_uri": self.redirect_uri,
            "scope": self.settings.sso_scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        })
        sep = "&" if "?" in disc["authorization_endpoint"] else "?"
        return SsoStart(f"{disc['authorization_endpoint']}{sep}{query}", state, nonce, verifier)

    def finish(self, code: str, nonce: str, verifier: str, now: float | None = None) -> SsoUser:
        disc = self.discovery()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "client_id": self.settings.sso_client_id,
            "code_verifier": verifier,
        }
        if self.client_secret:
            form["client_secret"] = self.client_secret
        try:
            resp = self._http.post(disc["token_endpoint"], data=form, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise SsoError("The identity provider cannot be reached.") from exc
        if resp.status_code != 200:
            raise SsoError("The identity provider refused the sign-in code.")
        tokens = resp.json()
        id_token = tokens.get("id_token")
        if not id_token:
            raise SsoError("The identity provider sent no ID token (is the openid scope allowed?).")
        claims = _jwt_claims(id_token)
        self._check_claims(claims, disc["issuer"], nonce, now if now is not None else time.time())

        groups_raw = claims.get(self.settings.sso_groups_claim)
        if groups_raw is None and "_claim_names" in claims and self.settings.sso_groups_claim in claims["_claim_names"]:
            raise SsoError(
                "Your account is in too many groups for the token. Ask for the SSO app to send "
                "only the SENTINEL groups."
            )
        if groups_raw is None and disc.get("userinfo_endpoint") and tokens.get("access_token"):
            info = self._userinfo(disc["userinfo_endpoint"], tokens["access_token"])
            groups_raw = info.get(self.settings.sso_groups_claim)
            claims = {**info, **claims}
        if isinstance(groups_raw, str):
            groups_raw = [groups_raw]
        groups = [group_name(g) for g in (groups_raw or [])]

        raw_name = claims.get(self.settings.sso_username_claim) or claims.get("upn") or claims.get("email") or claims.get("sub")
        if not raw_name:
            raise SsoError("The token has no user name.")
        username = username_from(str(raw_name))
        display = str(claims.get("name") or username)
        return SsoUser(username=username, display_name=display, groups=groups)

    def _userinfo(self, url: str, access_token: str) -> dict[str, Any]:
        try:
            resp = self._http.get(url, headers={"Authorization": f"Bearer {access_token}"})
            if resp.status_code == 200:
                return resp.json()
        except (httpx.HTTPError, ValueError):
            pass
        return {}

    def _check_claims(self, claims: dict[str, Any], issuer: str, nonce: str, now: float) -> None:
        if claims.get("iss") != issuer:
            raise SsoError("The ID token is from another issuer.")
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        if self.settings.sso_client_id not in auds:
            raise SsoError("The ID token is for another application.")
        if len(auds) > 1 and claims.get("azp") not in (None, self.settings.sso_client_id):
            raise SsoError("The ID token is for another application.")
        try:
            exp = float(claims.get("exp", 0))
        except (TypeError, ValueError):
            exp = 0.0
        if exp + _CLOCK_SKEW_S < now:
            raise SsoError("The ID token has expired. Check the SENTINEL server clock.")
        if claims.get("nonce") != nonce:
            raise SsoError("The sign-in answer does not match this browser. Try again.")


def sso_config_problem(settings: Settings) -> str | None:
    """Why SSO cannot start, or None."""
    if not settings.sso_enabled:
        return "SSO is off"
    if not settings.sso_issuer.startswith("https://"):
        return "SENTINEL_SSO_ISSUER must be an https:// URL"
    if not settings.sso_client_id:
        return "SENTINEL_SSO_CLIENT_ID is not set"
    return None
