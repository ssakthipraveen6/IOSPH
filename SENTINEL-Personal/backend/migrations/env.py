from logging.config import fileConfig
import os
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

from sentinel.db import Base
import sentinel.models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
# Real deployments pass the DSN in the environment so no password sits in alembic.ini.
# When it is not in the environment, read the same sentinel.env the services read
# (SENTINEL_CONFIG_FILE, default C:\sentinel\config\sentinel.env), exactly as install.ps1
# and sentinel-launch do, so a hand-run `alembic upgrade head` uses the real database.
if not os.environ.get("SENTINEL_DATABASE_URL"):
    _env_file = Path(os.environ.get("SENTINEL_CONFIG_FILE", r"C:\sentinel\config\sentinel.env"))
    if _env_file.is_file():
        from sentinel.launch import load_env_file

        load_env_file(_env_file)
        os.environ["SENTINEL_CONFIG_FILE"] = str(_env_file)
if os.environ.get("SENTINEL_DATABASE_URL"):
    config.set_main_option("sqlalchemy.url", os.environ["SENTINEL_DATABASE_URL"])

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _widen_version_column(connection) -> None:
    """Alembic's alembic_version.version_num is VARCHAR(32); some revision ids are longer.

    PostgreSQL enforces the length, so the upgrade to 0025 failed and rolled back every
    revision in the same run. Create or widen the column to 64 before migrating.
    SQLite does not enforce VARCHAR lengths, so it needs nothing.
    """
    if connection.dialect.name != "postgresql":
        return
    from sqlalchemy import text

    connection.execute(text(
        "CREATE TABLE IF NOT EXISTS alembic_version ("
        "version_num VARCHAR(64) NOT NULL, "
        "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
    ))
    connection.execute(text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)"))
    connection.commit()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    password_secret = os.environ.get("SENTINEL_DATABASE_PASSWORD_SECRET", "")
    if password_secret:
        # Same CyberArk lookup as the services; nothing is written to alembic.ini.
        from sentinel.config import Settings
        from sentinel.db import _attach_password
        from sentinel.secrets import configure_secrets

        configure_secrets(Settings())
        _attach_password(connectable, password_secret)
    with connectable.connect() as connection:
        _widen_version_column(connection)
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
