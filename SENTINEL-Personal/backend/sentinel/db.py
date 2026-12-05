from collections.abc import Generator
from typing import Any
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import DateTime, Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator


class UtcDateTime(TypeDecorator):
    """Stores timezone-aware UTC datetimes and ensures UTC tzinfo on read (for SQLite)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        return self.process_bind_param(value, dialect)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for SENTINEL models."""


def _attach_password(engine: Engine, password_secret: str) -> None:
    """Read the PostgreSQL password from the secret store on each new connection."""
    from sqlalchemy import event

    @event.listens_for(engine, "do_connect")
    def _provide_password(dialect, conn_rec, cargs, cparams):  # noqa: ANN001
        if not cparams.get("password"):
            from sentinel.secrets import get_secret

            cparams["password"] = get_secret(password_secret)


def pool_options(settings: Any) -> dict[str, int]:
    """PostgreSQL pool settings from sentinel.env (SENTINEL_DB_POOL_*)."""
    return {
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout_s,
        "pool_recycle": settings.db_pool_recycle_s,
    }


def make_engine(database_url: str, password_secret: str = "", pool: dict[str, int] | None = None) -> Engine:
    """Create the engine. With ``password_secret`` the password comes from CyberArk at
    connect time, so the URL in sentinel.env never holds it. ``pool`` sets the
    PostgreSQL connection pool (see ``pool_options``)."""
    if database_url.startswith("postgresql"):
        engine = create_engine(database_url, future=True, pool_pre_ping=True, **(pool or {}))
        if password_secret:
            _attach_password(engine, password_secret)
        return engine
    if database_url == "sqlite:///:memory:":
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(database_url, connect_args=connect_args, future=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session
