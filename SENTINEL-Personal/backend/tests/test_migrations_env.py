"""A hand-run `alembic` reads the same sentinel.env as the services (go-live fixes, step 1).

Before, migrations/env.py only looked at the SENTINEL_DATABASE_URL environment variable, so
`alembic upgrade head` run by hand on a VM went to alembic.ini's localhost database.
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).parents[1]


def _alembic(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                          capture_output=True, text=True, timeout=120)


def _env_without_sentinel_settings() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("SENTINEL_")}


def test_alembic_uses_the_database_named_in_sentinel_env(tmp_path):
    db = tmp_path / "from-env-file.db"
    env_file = tmp_path / "sentinel.env"
    env_file.write_text(
        f"SENTINEL_DATABASE_URL=sqlite:///{db.as_posix()}\nSENTINEL_DATABASE_PASSWORD_SECRET=\n", encoding="utf-8"
    )
    env = _env_without_sentinel_settings() | {"SENTINEL_CONFIG_FILE": str(env_file)}
    result = _alembic(["current"], env)
    assert result.returncode == 0, result.stderr
    assert db.exists()


def test_database_url_in_the_environment_still_wins(tmp_path):
    from_var = tmp_path / "from-env-var.db"
    from_file = tmp_path / "from-env-file.db"
    env_file = tmp_path / "sentinel.env"
    env_file.write_text(f"SENTINEL_DATABASE_URL=sqlite:///{from_file.as_posix()}\n", encoding="utf-8")
    env = _env_without_sentinel_settings() | {
        "SENTINEL_CONFIG_FILE": str(env_file),
        "SENTINEL_DATABASE_URL": f"sqlite:///{from_var.as_posix()}",
    }
    result = _alembic(["current"], env)
    assert result.returncode == 0, result.stderr
    assert from_var.exists()
    assert not from_file.exists()
