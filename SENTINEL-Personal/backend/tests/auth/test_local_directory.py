from pathlib import Path

from fastapi.testclient import TestClient
import pytest
import yaml

from sentinel.auth.ldap import BadCredentials, LocalDirectory, hash_password, verify_password
from sentinel.config import Settings
from sentinel.main import check_startup, create_app


def _write_users(path: Path, users: list[dict]) -> None:
    path.write_text(yaml.safe_dump({"users": users}, sort_keys=False), encoding="utf-8")


def test_hash_and_verify_password_roundtrip():
    encoded = hash_password("S3cur3-Intranet!")
    assert encoded.startswith("scrypt$")
    assert verify_password("S3cur3-Intranet!", encoded)
    assert not verify_password("wrong-password", encoded)
    assert not verify_password("S3cur3-Intranet!", "invalid-hash-format")
    assert not verify_password("", encoded)


def test_local_directory_authenticates_and_reloads(tmp_path: Path):
    users_file = tmp_path / "local-users.yaml"
    _write_users(
        users_file,
        [
            {
                "username": "alice",
                "display_name": "Alice SRE",
                "email": "alice@corp.local",
                "password_hash": hash_password("alice-pass"),
                "groups": ["sentinel-admins"],
                "enabled": True,
            },
            {
                "username": "bob",
                "password_hash": hash_password("bob-pass"),
                "groups": ["sentinel-viewers"],
                "enabled": False,
            },
        ],
    )

    d = LocalDirectory(users_file)
    u = d.authenticate("alice", "alice-pass")
    assert u.username == "alice"
    assert u.display_name == "Alice SRE"
    assert u.email == "alice@corp.local"
    assert u.groups == ["sentinel-admins"]
    assert d.groups("alice") == ["sentinel-admins"]

    with pytest.raises(BadCredentials):
        d.authenticate("alice", "bad-pass")
    with pytest.raises(BadCredentials):
        d.authenticate("bob", "bob-pass")
    with pytest.raises(BadCredentials):
        d.authenticate("unknown", "anything")

    # Hot-reload: enable bob and add charlie without restarting
    _write_users(
        users_file,
        [
            {
                "username": "bob",
                "password_hash": hash_password("bob-pass"),
                "groups": ["sentinel-operators"],
                "enabled": True,
            }
        ],
    )
    b = d.authenticate("bob", "bob-pass")
    assert b.groups == ["sentinel-operators"]
    with pytest.raises(BadCredentials):
        d.authenticate("alice", "alice-pass")


def test_local_directory_works_in_prod_startup_and_api_login(tmp_path: Path):
    users_file = tmp_path / "local-users.yaml"
    _write_users(
        users_file,
        [
            {
                "username": "sre_admin",
                "display_name": "SRE Admin",
                "password_hash": hash_password("intranet-secret"),
                "groups": ["sentinel-admins"],
            }
        ],
    )
    settings = Settings(
        environment="prod",
        directory="local",
        local_users_file=users_file,
        secret_provider="ccp",
        session_key_secret="",
        session_secret="x" * 40,
        ssh_known_hosts="/etc/sentinel/known_hosts",
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        inventory_dir=Path("../fixtures/inventory-example"),
    )
    assert check_startup(settings) == []

    app = create_app(settings=settings)
    with TestClient(app, base_url="https://testserver") as client:
        bad = client.post("/api/auth/login", json={"username": "sre_admin", "password": "wrong"})
        assert bad.status_code == 401

        ok = client.post("/api/auth/login", json={"username": "sre_admin", "password": "intranet-secret"})
        assert ok.status_code == 200
        assert ok.json()["user"]["username"] == "sre_admin"
        assert ok.json()["user"]["role"] == "admin"

        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["username"] == "sre_admin"
