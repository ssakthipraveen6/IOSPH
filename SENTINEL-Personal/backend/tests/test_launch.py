import os

from sentinel.launch import load_env_file


def test_load_env_file_sets_os_environ(tmp_path, monkeypatch):
    env_file = tmp_path / "sentinel.env"
    env_file.write_text(
        "# comment\nSENTINEL_ENVIRONMENT=prod\nSENTINEL_SITE=\"site1\"\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SENTINEL_ENVIRONMENT", "staging")
    monkeypatch.setenv("SENTINEL_SITE", "site1")
    loaded = load_env_file(env_file)
    assert loaded["SENTINEL_ENVIRONMENT"] == "prod"
    assert loaded["SENTINEL_SITE"] == "site1"
    assert os.environ["SENTINEL_ENVIRONMENT"] == "prod"
    assert os.environ["SENTINEL_SITE"] == "site1"
