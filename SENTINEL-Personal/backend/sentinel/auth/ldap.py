from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
from typing import Any, Protocol

import ldap3
from ldap3.core.exceptions import LDAPBindError, LDAPException
from ldap3.utils.conv import escape_filter_chars
import yaml

from sentinel.config import Settings


class BadCredentials(Exception):
    """Raised when username or password is incorrect."""


class DirectoryUnavailable(Exception):
    """Raised when the AD/LDAP directory cannot be reached."""


@dataclass
class DirectoryUser:
    """User record returned by directory authentication."""

    username: str
    display_name: str
    email: str
    groups: list[str]


class Directory(Protocol):
    """Authentication directory protocol."""

    def authenticate(self, username: str, password: str) -> DirectoryUser: ...
    def groups(self, username: str) -> list[str]: ...


class LdapDirectory:
    """Active Directory / LDAP authentication over LDAPS."""

    def __init__(self, settings: Settings, conn_factory: Any = None) -> None:
        self.settings = settings
        self._conn_factory = conn_factory or ldap3.Connection

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if not username or not password:
            raise BadCredentials("Empty credentials")
        try:
            server = ldap3.Server(self.settings.ldap_url, use_ssl=True, get_info=ldap3.NONE)
            user_dn = f"{username}@{self.settings.ldap_upn_suffix}" if "@" not in username else username
            conn = self._conn_factory(server, user=user_dn, password=password, auto_bind=True)
        except LDAPBindError as exc:
            raise BadCredentials("Invalid credentials") from exc
        except LDAPException as exc:
            raise DirectoryUnavailable(str(exc)) from exc

        try:
            safe_user = escape_filter_chars(username)
            conn.search(
                search_base=self.settings.ldap_base_dn,
                search_filter=f"(sAMAccountName={safe_user})",
                attributes=["displayName", "mail", "memberOf"],
            )
            if not conn.entries:
                return DirectoryUser(username=username, display_name=username, email="", groups=[])
            entry = conn.entries[0]
            display_name = str(entry.displayName) if hasattr(entry, "displayName") else username
            email = str(entry.mail) if hasattr(entry, "mail") else ""
            raw_groups = list(entry.memberOf) if hasattr(entry, "memberOf") else []
            groups = [g.split(",")[0].removeprefix("CN=") for g in raw_groups]
            return DirectoryUser(username=username, display_name=display_name, email=email, groups=groups)
        finally:
            conn.unbind()

    def groups(self, username: str) -> list[str]:
        try:
            server = ldap3.Server(self.settings.ldap_url, use_ssl=True, get_info=ldap3.NONE)
            conn = self._conn_factory(server, auto_bind=True)
        except LDAPException as exc:
            raise DirectoryUnavailable(str(exc)) from exc
        try:
            safe_user = escape_filter_chars(username)
            conn.search(
                search_base=self.settings.ldap_base_dn,
                search_filter=f"(sAMAccountName={safe_user})",
                attributes=["memberOf"],
            )
            if not conn.entries:
                return []
            raw_groups = list(conn.entries[0].memberOf) if hasattr(conn.entries[0], "memberOf") else []
            return [g.split(",")[0].removeprefix("CN=") for g in raw_groups]
        finally:
            conn.unbind()


class StagingFakeDirectory:
    """Local staging-only fake directory with default admin ('admin', 'dev') and user ('user') roles."""

    def __init__(
        self,
        admin_users: list[str] | None = None,
        viewer_users: list[str] | None = None,
    ) -> None:
        self._admins = set(admin_users if admin_users is not None else ["dev", "admin"])
        self._viewers = set(viewer_users if viewer_users is not None else ["user"])

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if not password:
            raise BadCredentials("Invalid credentials")
        if username in self._admins:
            return DirectoryUser(
                username=username,
                display_name=username,
                email=f"{username}@sentinel.local",
                groups=["sentinel-admins"],
            )
        if username in self._viewers:
            return DirectoryUser(
                username=username,
                display_name=username,
                email=f"{username}@sentinel.local",
                groups=["sentinel-viewers"],
            )
        raise BadCredentials("Invalid credentials")

    def groups(self, username: str) -> list[str]:
        if username in self._admins:
            return ["sentinel-admins"]
        if username in self._viewers:
            return ["sentinel-viewers"]
        return []


def hash_password(password: str) -> str:
    """Hash a password with scrypt (`scrypt$N$r$p$salt_hex$hash_hex`)."""
    n, r, p = 16384, 8, 1
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time verification of a `scrypt$...` password hash."""
    if not password or not encoded:
        return False
    parts = encoded.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


class LocalDirectory:
    """Local YAML-backed user directory with scrypt password hashes (for intranet use before SSO/LDAP)."""

    def __init__(self, users_file: Path | str) -> None:
        self._path = Path(users_file)
        self._mtime_ns: int = -1
        self._users: dict[str, dict[str, Any]] = {}

    def _resolve_path(self) -> Path:
        if self._path.exists() or self._path.is_absolute():
            return self._path
        parent_rel = Path("..") / self._path
        return parent_rel if parent_rel.exists() else self._path

    def _load(self) -> dict[str, dict[str, Any]]:
        path = self._resolve_path()
        if not path.exists():
            self._users = {}
            self._mtime_ns = -1
            return self._users
        mtime_ns = path.stat().st_mtime_ns
        if mtime_ns == self._mtime_ns:
            return self._users
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        entries = raw.get("users") or []
        users: dict[str, dict[str, Any]] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            uname = str(item.get("username") or "").strip()
            if uname:
                users[uname] = item
        self._users = users
        self._mtime_ns = mtime_ns
        return self._users

    def authenticate(self, username: str, password: str) -> DirectoryUser:
        if not username or not password:
            raise BadCredentials("Invalid credentials")
        entry = self._load().get(username)
        if not entry or entry.get("enabled", True) is False:
            raise BadCredentials("Invalid credentials")
        if not verify_password(password, str(entry.get("password_hash") or "")):
            raise BadCredentials("Invalid credentials")
        groups = [str(g) for g in (entry.get("groups") or []) if g]
        return DirectoryUser(
            username=username,
            display_name=str(entry.get("display_name") or username),
            email=str(entry.get("email") or f"{username}@sentinel.local"),
            groups=groups,
        )

    def groups(self, username: str) -> list[str]:
        entry = self._load().get(username)
        if not entry or entry.get("enabled", True) is False:
            return []
        return [str(g) for g in (entry.get("groups") or []) if g]
