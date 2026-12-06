from dataclasses import dataclass
from typing import Any, Protocol

import ldap3
from ldap3.core.exceptions import LDAPBindError, LDAPException
from ldap3.utils.conv import escape_filter_chars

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
