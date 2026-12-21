from typing import Any

from sqlalchemy import JSON, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base

SECRET_VALUE_KEYS = {"password", "token", "api_key", "secret_value"}


class SettingRow(Base):
    """Key-value settings stored in PostgreSQL."""

    __tablename__ = "settings"

    section: Mapped[str] = mapped_column(Text, primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        default=dict,
    )


def redact_settings(data: Any) -> Any:
    if isinstance(data, dict):
        return {
            k: ("••••" if k in SECRET_VALUE_KEYS else redact_settings(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact_settings(x) for x in data]
    return data


def load_all_settings(session: Session) -> dict[str, dict[str, Any]]:
    rows = session.scalars(select(SettingRow)).all()
    return {r.section: redact_settings(r.data) for r in rows}


def save_section(session: Session, section: str, data: dict[str, Any]) -> dict[str, Any]:
    row = session.get(SettingRow, section)
    old_data = dict(row.data) if row else {}
    if row is None:
        row = SettingRow(section=section, data=data)
        session.add(row)
    else:
        row.data = data
    session.commit()
    if section == "switches":
        from sentinel.switches import invalidate_switch_cache

        invalidate_switch_cache()
    return {"old": redact_settings(old_data), "new": redact_settings(data)}
