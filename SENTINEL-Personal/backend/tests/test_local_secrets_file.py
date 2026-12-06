"""Tests for staging-only local secrets file support in EnvProvider."""
import pytest

from sentinel.secrets import SecretMissing, SecretRef
from sentinel.secrets.env import EnvProvider


def test_env_provider_reads_local_secrets_file_and_rejects_placeholders(tmp_path, monkeypatch):
    f = tmp_path / "secrets.local.env"
    f.write_text(
        "SENTINEL_SECRET_VICTORIA_PASSWORD=real-test-pass\n"
        "SENTINEL_SECRET_CLICKHOUSE_PASSWORD=FILL-clickhouse-password\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SENTINEL_LOCAL_SECRETS_FILE", str(f))
    monkeypatch.delenv("SENTINEL_SECRET_VICTORIA_PASSWORD", raising=False)
    monkeypatch.delenv("SENTINEL_SECRET_CLICKHOUSE_PASSWORD", raising=False)

    prov = EnvProvider("staging")
    assert prov.fetch(SecretRef("", "", "victoria-password")) == "real-test-pass"

    with pytest.raises(SecretMissing):
        prov.fetch(SecretRef("", "", "clickhouse-password"))

    with pytest.raises(PermissionError):
        EnvProvider("prod").fetch(SecretRef("", "", "victoria-password"))
