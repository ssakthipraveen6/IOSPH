"""Tests for default admin/user roles and manual member lists."""
from sentinel.auth.ldap import StagingFakeDirectory
from sentinel.auth.roles import Role, resolve_user_role
from sentinel.config import Settings


def test_fake_directory_supports_default_admin_and_user():
    d = StagingFakeDirectory()
    admin_u = d.authenticate("admin", "pw")
    assert admin_u.username == "admin"
    assert admin_u.display_name == "admin"
    assert "sentinel-admins" in admin_u.groups

    viewer_u = d.authenticate("user", "pw")
    assert viewer_u.username == "user"
    assert viewer_u.display_name == "user"
    assert "sentinel-viewers" in viewer_u.groups


def test_resolve_user_role_uses_configured_member_lists():
    settings = Settings(admin_users=["dev", "admin", "alice"], viewer_users=["user", "bob"])
    assert resolve_user_role("alice", [], settings) == Role.admin
    assert resolve_user_role("bob", [], settings) == Role.viewer
    assert resolve_user_role("unknown", [], settings) is None
