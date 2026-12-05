import logging
import pytest

from sentinel.config import Settings
from sentinel.main import StartupError, check_startup, create_app
from sentinel.secrets import SecretRef


class FakeProvider:
    def fetch(self, ref: SecretRef) -> str:
        return "val"


def test_prod_weak_settings_raise_startup_error(tmp_path):
    s = Settings(
        environment="prod",
        inventory_dir=tmp_path,
        secret_provider="env",
        directory="fake",
        session_key_secret="",
        ai_base_url="https://evil.example.com/v1",
        ai_allowed_hosts=["ai.corp.local"],
    )
    problems = check_startup(s)
    assert len(problems) == 5
    with pytest.raises(StartupError) as exc:
        create_app(s, secret_provider=FakeProvider())
    msg = str(exc.value)
    assert "session_secret" in msg
    assert "secret_provider" in msg
    assert "directory" in msg
    assert "ai_base_url" in msg
    assert "ssh_known_hosts" in msg


def test_staging_logs_warning_and_starts(tmp_path, caplog):
    s = Settings(
        environment="staging",
        inventory_dir=tmp_path,
        database_url="sqlite:///:memory:",
        secret_provider="env",
        directory="fake",
        session_key_secret="",
    )
    with caplog.at_level(logging.WARNING):
        app = create_app(s, secret_provider=FakeProvider())
    assert app is not None
    assert any("session_secret" in rec.message for rec in caplog.records)


def test_prod_requires_smtp_when_recipients_set():
    from sentinel.config import Settings
    from sentinel.main import check_startup

    problems = check_startup(Settings(manager_emails=["m@corp"], smtp_host=""))
    assert any("smtp_host" in p for p in problems)
    problems = check_startup(Settings(manager_emails=["m@corp"], smtp_host="relay.corp"))
    assert not any("smtp_host" in p for p in problems)


def test_session_key_comes_from_the_secret_store(tmp_path):
    class KeyProvider:
        def fetch(self, ref: SecretRef) -> str:
            return "k" * 40 if ref.object == "session-signing-key" else "val"

    s = Settings(environment="staging", inventory_dir=tmp_path, database_url="sqlite:///:memory:", directory="fake")
    app = create_app(s, secret_provider=KeyProvider())
    assert app.state.settings.session_secret == "k" * 40
    assert not any("session_secret" in p for p in check_startup(s))
