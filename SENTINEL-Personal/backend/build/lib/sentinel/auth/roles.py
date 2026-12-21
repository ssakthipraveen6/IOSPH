from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
import logging

from fastapi import Depends, HTTPException, Request, Response

from sentinel.auth.ldap import DirectoryUnavailable
from sentinel.auth.session import SESSION_COOKIE, SESSION_MAX_AGE, sign_session, verify_session

logger = logging.getLogger(__name__)


class Role(StrEnum):
    """Access roles ordered from lowest to highest privilege."""

    viewer = "viewer"
    operator = "operator"
    manager = "manager"
    admin = "admin"


ROLE_RANK: dict[Role, int] = {
    Role.viewer: 1,
    Role.operator: 2,
    Role.manager: 3,
    Role.admin: 4,
}


@dataclass
class SessionUser:
    """Authenticated user extracted from the signed session cookie."""

    username: str
    display_name: str
    role: Role
    environments: list[str]


def role_for_groups(groups: list[str], mapping: dict[str, str]) -> Role | None:
    """Return the highest mapped Role for the user's AD groups, or None."""
    best: Role | None = None
    for group in groups:
        mapped = mapping.get(group)
        if mapped is None:
            continue
        try:
            role = Role(mapped)
        except ValueError:
            continue
        if best is None or ROLE_RANK[role] > ROLE_RANK[best]:
            best = role
    return best


def resolve_user_role(username: str, groups: list[str], settings) -> Role | None:
    """Resolve role from AD groups plus configured admin_users / viewer_users lists."""
    role = role_for_groups(groups, settings.group_roles)
    if username in getattr(settings, "admin_users", ()):
        return Role.admin
    if role is None and username in getattr(settings, "viewer_users", ()):
        return Role.viewer
    return role


def get_current_user(request: Request, response: Response) -> SessionUser:
    """Extract and verify the signed session cookie, re-checking AD groups hourly."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not signed in.")
    settings = request.app.state.settings
    data = verify_session(token, settings.session_secret)
    if data is None:
        raise HTTPException(status_code=401, detail="Session expired or invalid.")

    role = Role(data["role"])
    checked_raw = data.get("checked_at")
    now = datetime.now(timezone.utc)
    needs_recheck = True
    if checked_raw:
        try:
            checked_at = datetime.fromisoformat(str(checked_raw).replace("Z", "+00:00"))
            needs_recheck = (now - checked_at) > timedelta(hours=1)
        except ValueError:
            needs_recheck = True

    if needs_recheck and data.get("via") == "sso" and not settings.sso_ldap_recheck:
        needs_recheck = False  # roles from the SSO token hold until the session ends

    if needs_recheck:
        directory = request.app.state.directory
        try:
            groups = directory.groups(data["username"])
            new_role = resolve_user_role(data["username"], groups, settings)
            if new_role is None:
                raise HTTPException(status_code=401, detail="You are no longer in a SENTINEL group.")
            role = new_role
            refreshed = {**data, "role": str(role), "checked_at": now.isoformat()}
            response.set_cookie(
                key=SESSION_COOKIE,
                value=sign_session(refreshed, settings.session_secret),
                max_age=SESSION_MAX_AGE,
                httponly=True,
                secure=settings.environment == "prod",
                samesite="strict",
                path="/",
            )
        except DirectoryUnavailable:
            logger.warning("Directory unavailable during hourly role re-check for %s", data["username"])

    return SessionUser(
        username=data["username"],
        display_name=data["display_name"],
        role=role,
        environments=data.get("environments", [settings.environment]),
    )


def require_role(min_role: Role):
    """FastAPI dependency enforcing minimum role and CSRF on non-GET requests."""

    def _dependency(
        request: Request,
        user: SessionUser = Depends(get_current_user),
    ) -> SessionUser:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            csrf_cookie = request.cookies.get("sentinel_csrf")
            csrf_header = request.headers.get("X-CSRF-Token")
            if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
                raise HTTPException(status_code=403, detail="CSRF token missing or invalid.")
        if ROLE_RANK[user.role] < ROLE_RANK[min_role]:
            raise HTTPException(status_code=403, detail="Insufficient role.")
        return user

    return _dependency
