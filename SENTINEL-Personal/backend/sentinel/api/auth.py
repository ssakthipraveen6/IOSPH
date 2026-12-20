from datetime import datetime, timedelta, timezone
import logging
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import BigInteger, Integer, Text, delete, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.envscope import allowed_environments
from sentinel.audit import record
from sentinel.auth.ldap import BadCredentials, DirectoryUnavailable
from sentinel.auth.roles import Role, SessionUser, get_current_user, require_role, resolve_user_role
from sentinel.auth.sso import OidcClient, SsoError, sso_config_problem
from sentinel.auth.session import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    new_csrf_token,
    sign_session,
)
from sentinel.db import Base, UtcDateTime, get_session

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

SSO_STATE_COOKIE = "sentinel_sso"
SSO_STATE_MAX_AGE = 600

MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=15)
_VALID_USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class LoginFailureRow(Base):
    """Shared sign-in failure log for rate limiting across instances."""

    __tablename__ = "login_failures"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    username: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class LoginBody(BaseModel):
    username: str
    password: str


def _user_dict(user: SessionUser) -> dict:
    return {
        "username": user.username,
        "display_name": user.display_name,
        "role": str(user.role),
        "environments": user.environments,
    }


@router.post("/login")
def login(
    body: LoginBody,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
):
    if not _VALID_USERNAME_RE.match(body.username):
        return JSONResponse(status_code=401, content={"error": "Wrong username or password."})

    settings = request.app.state.settings
    directory = request.app.state.directory
    now = datetime.now(timezone.utc)
    cutoff = now - FAILURE_WINDOW

    session.execute(delete(LoginFailureRow).where(LoginFailureRow.at <= cutoff))
    recent_count = session.scalar(
        select(func.count())
        .select_from(LoginFailureRow)
        .where(LoginFailureRow.username == body.username, LoginFailureRow.at > cutoff)
    ) or 0

    if recent_count >= MAX_FAILURES:
        session.commit()
        record(session, body.username, "auth.login_rate_limited", body.username)
        return JSONResponse(
            status_code=429,
            content={"error": "Too many failed sign-in attempts. Try again later."},
        )

    try:
        dir_user = directory.authenticate(body.username, body.password)
    except BadCredentials:
        session.add(LoginFailureRow(username=body.username, at=now))
        session.commit()
        record(session, body.username, "auth.login_failed", body.username, {"reason": "bad_credentials"})
        return JSONResponse(
            status_code=401,
            content={"error": "Wrong username or password."},
        )
    except DirectoryUnavailable:
        record(session, body.username, "auth.login_failed", body.username, {"reason": "directory_unavailable"})
        return JSONResponse(
            status_code=503,
            content={"error": "Sign-in service unavailable."},
        )

    role = resolve_user_role(dir_user.username, dir_user.groups, settings)
    if role is None:
        record(session, body.username, "auth.login_failed", body.username, {"reason": "no_group"})
        return JSONResponse(
            status_code=403,
            content={"error": "You are not in a SENTINEL group."},
        )

    if getattr(settings, "admin_requires_sso", False) and role in (Role.admin, Role.manager):
        # Final plan E4: admins and managers sign in only through SSO (MFA is enforced there).
        record(session, body.username, "auth.login_failed", body.username, {"reason": "sso_required", "role": str(role)})
        return JSONResponse(
            status_code=403,
            content={"error": "Admins and managers sign in with SSO. Use the SSO button."},
        )

    session.execute(delete(LoginFailureRow).where(LoginFailureRow.username == body.username))
    session.commit()

    return _start_session(response, session, settings, dir_user.username, dir_user.display_name, role, "password")


def _start_session(
    response: Response,
    session: Session,
    settings,
    username: str,
    display_name: str,
    role: Role,
    via: str,
) -> dict:
    """Set the signed session and CSRF cookies on ``response`` and audit the sign-in."""
    now = datetime.now(timezone.utc)
    environments = allowed_environments(settings)
    payload = {
        "username": username,
        "display_name": display_name,
        "role": str(role),
        "environments": environments,
        "checked_at": now.isoformat(),
        "via": via,
    }
    token = sign_session(payload, settings.session_secret)
    csrf = new_csrf_token()
    secure = settings.environment == "prod"

    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf,
        max_age=SESSION_MAX_AGE,
        httponly=False,
        secure=secure,
        samesite="strict",
        path="/",
    )
    record(session, username, "auth.login", username, {"role": str(role), "via": via})
    return {
        "user": {
            "username": username,
            "display_name": display_name,
            "role": str(role),
            "environments": environments,
        }
    }


@router.get("/methods")
def sign_in_methods(request: Request) -> dict:
    """What the login page offers (no sign-in needed)."""
    settings = request.app.state.settings
    sso_on = sso_config_problem(settings) is None
    return {"password": True, "sso": {"enabled": sso_on, "label": settings.sso_label if sso_on else None}}


def _sso_client(request: Request) -> OidcClient:
    client = getattr(request.app.state, "sso", None)
    if client is not None:
        return client
    settings = request.app.state.settings
    secret: str | None = None
    if settings.sso_client_secret_secret:
        from sentinel.secrets import get_secret

        try:
            secret = get_secret(settings.sso_client_secret_secret)
        except Exception as exc:
            raise SsoError("The SSO client secret cannot be read from the vault.") from exc
    client = OidcClient(settings, secret)
    request.app.state.sso = client
    return client


def _state_serializer(settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt="sentinel-sso-state")


def _safe_next(next_path: str | None) -> str:
    if not next_path or not next_path.startswith("/") or next_path.startswith("//") or "\\" in next_path:
        return "/"
    return next_path


def _sso_failed(message: str) -> RedirectResponse:
    resp = RedirectResponse("/?sso_error=" + quote(message), status_code=302)
    resp.delete_cookie(SSO_STATE_COOKIE, path="/api/auth/sso")
    return resp


@router.get("/sso/start")
def sso_start(request: Request, next: str | None = Query(default=None)):
    settings = request.app.state.settings
    problem = sso_config_problem(settings)
    if problem:
        return JSONResponse(status_code=404, content={"error": problem})
    try:
        start = _sso_client(request).start()
    except SsoError as exc:
        return _sso_failed(str(exc))
    resp = RedirectResponse(start.url, status_code=302)
    state = _state_serializer(settings).dumps(
        {"state": start.state, "nonce": start.nonce, "verifier": start.verifier, "next": _safe_next(next)}
    )
    # Lax, not strict: the identity provider sends the browser back from another site.
    resp.set_cookie(
        key=SSO_STATE_COOKIE,
        value=state,
        max_age=SSO_STATE_MAX_AGE,
        httponly=True,
        secure=settings.environment == "prod",
        samesite="lax",
        path="/api/auth/sso",
    )
    return resp


@router.get("/sso/callback")
def sso_callback(
    request: Request,
    session: Session = Depends(get_session),
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
):
    settings = request.app.state.settings
    if sso_config_problem(settings):
        return _sso_failed("SSO is not set up on this server.")
    if error:
        logger.info("SSO sign-in refused by the identity provider: %s %s", error, error_description or "")
        return _sso_failed("The identity provider did not sign you in.")
    raw = request.cookies.get(SSO_STATE_COOKIE)
    try:
        saved = _state_serializer(settings).loads(raw or "", max_age=SSO_STATE_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return _sso_failed("The sign-in took too long or started in another browser. Try again.")
    if not code or not state or state != saved.get("state"):
        return _sso_failed("The sign-in answer does not match this browser. Try again.")
    try:
        user = _sso_client(request).finish(code, saved["nonce"], saved["verifier"])
    except SsoError as exc:
        record(session, "sso", "auth.login_failed", "sso", {"reason": str(exc)})
        return _sso_failed(str(exc))

    role = resolve_user_role(user.username, user.groups, settings)
    if role is None:
        record(session, user.username, "auth.login_failed", user.username, {"reason": "no_group", "via": "sso"})
        return _sso_failed("You are not in a SENTINEL group.")
    resp = RedirectResponse(_safe_next(saved.get("next")), status_code=302)
    resp.delete_cookie(SSO_STATE_COOKIE, path="/api/auth/sso")
    _start_session(resp, session, settings, user.username, user.display_name, role, "sso")
    return resp


@router.get("/me")
def me(user: SessionUser = Depends(get_current_user)) -> dict:
    return {"user": _user_dict(user)}


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> None:
    record(session, user.username, "auth.logout", user.username)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
