from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from sentinel.db import Base
import sentinel.models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
# Real deployments pass the DSN in the environment so no password sits in alembic.ini.
if os.environ.get("SENTINEL_DATABASE_URL"):
    config.set_main_option("sqlalchemy.url", os.environ["SENTINEL_DATABASE_URL"])

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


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
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
