import csv
from dataclasses import dataclass
from datetime import date, datetime
import io
from typing import Literal
from zoneinfo import ZoneInfo

import openpyxl
from sqlalchemy import Date, Text, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base


class RotaError(ValueError):
    """Raised when an on-call rota file has invalid rows."""


class OncallShiftRow(Base):
    """One day of the uploaded on-call rota for one region."""

    __tablename__ = "oncall_shifts"

    shift_date: Mapped[date] = mapped_column(Date, primary_key=True)
    region: Mapped[str] = mapped_column(Text, primary_key=True)
    primary: Mapped[str] = mapped_column(Text, nullable=False)
    secondary: Mapped[str] = mapped_column(Text, nullable=False)
    manager: Mapped[str] = mapped_column(Text, nullable=False)


@dataclass
class Shift:
    shift_date: date
    region: str
    primary: str
    secondary: str
    manager: str


def import_rota(data: bytes, fmt: Literal["xlsx", "csv"]) -> list[Shift]:
    """Parse an on-call rota from XLSX or CSV with columns Date|Region|Primary|Secondary|Manager."""
    rows: list[tuple[int, list[str]]] = []
    if fmt == "csv":
        reader = csv.reader(io.StringIO(data.decode("utf-8")))
        for idx, row in enumerate(reader, start=1):
            if idx == 1:
                continue
            rows.append((idx, row))
    else:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
        ws = wb.active
        for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            if idx == 1:
                continue
            rows.append((idx, ["" if v is None else str(v) for v in row]))

    shifts: list[Shift] = []
    errors: list[str] = []
    for row_num, cols in rows:
        if len(cols) < 5:
            errors.append(f"Row {row_num}: expected 5 columns")
            continue
        raw_date, region, primary, secondary, manager = [c.strip() for c in cols[:5]]
        try:
            parsed_date = date.fromisoformat(raw_date[:10])
        except ValueError:
            errors.append(f"Row {row_num}: invalid date '{raw_date}'")
            continue
        shifts.append(Shift(parsed_date, region, primary, secondary, manager))

    if errors:
        raise RotaError("; ".join(errors))
    return shifts


def on_call(now: datetime, region: str, shifts: list[Shift]) -> Shift | None:
    """Return the active shift for the given UTC instant in the region's local timezone."""
    try:
        tz = ZoneInfo(region)
    except Exception:
        tz = ZoneInfo("UTC")
    local_date = now.astimezone(tz).date()
    for s in shifts:
        if s.region == region and s.shift_date == local_date:
            return s
    return None


def save_rota(session: Session, shifts: list[Shift]) -> int:
    """Store uploaded shifts. A new upload replaces the rows for the same dates and regions."""
    for sh in shifts:
        session.execute(
            delete(OncallShiftRow).where(OncallShiftRow.shift_date == sh.shift_date, OncallShiftRow.region == sh.region)
        )
        session.add(
            OncallShiftRow(
                shift_date=sh.shift_date, region=sh.region, primary=sh.primary, secondary=sh.secondary, manager=sh.manager
            )
        )
    session.commit()
    return len(shifts)


def current_shift(session: Session, now: datetime, region: str) -> Shift | None:
    """The stored shift that covers ``now`` in ``region`` (an IANA time zone such as Asia/Kolkata)."""
    rows = session.scalars(select(OncallShiftRow).where(OncallShiftRow.region == region)).all()
    shifts = [Shift(r.shift_date, r.region, r.primary, r.secondary, r.manager) for r in rows]
    return on_call(now, region, shifts)
