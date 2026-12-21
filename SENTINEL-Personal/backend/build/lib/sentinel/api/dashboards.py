from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, JSON, Text, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import Base, get_session

router = APIRouter(prefix="/api/dashboards", tags=["dashboards"])


class PanelSpec(BaseModel):
    title: str
    queries: list[str]
    kind: Literal["line", "stat", "table"]
    unit: str = ""


class DashboardBody(BaseModel):
    title: str
    shared: bool = False
    panels: list[PanelSpec] = Field(default_factory=list, max_length=30)


class DashboardRow(Base):
    __tablename__ = "dashboards"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str] = mapped_column(Text, nullable=False)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    panels: Mapped[list[dict[str, Any]]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=list)


@router.get("")
def list_dashboards(
    user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    from sentinel.demo.guard import hide_demo

    rows = hide_demo(session.scalars(select(DashboardRow)).all(), lambda r: r.id)
    visible = [r for r in rows if r.shared or r.owner == user.username]
    return {
        "dashboards": [
            {"id": r.id, "title": r.title, "owner": r.owner, "shared": r.shared, "panels": r.panels}
            for r in visible
        ]
    }


def _ensure_unique_title(session: Session, owner: str, title: str, exclude_id: str | None = None) -> str:
    clean = title.strip()
    stmt = select(DashboardRow).where(
        DashboardRow.owner == owner,
        func.lower(func.trim(DashboardRow.title)) == clean.lower(),
    )
    if exclude_id is not None:
        stmt = stmt.where(DashboardRow.id != exclude_id)
    if session.scalars(stmt).first() is not None:
        raise HTTPException(status_code=409, detail="A dashboard with this title already exists")
    return clean


@router.post("")
def create_dashboard(
    body: DashboardBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    clean_title = _ensure_unique_title(session, user.username, body.title)
    row = DashboardRow(
        id=str(uuid.uuid4()),
        title=clean_title,
        owner=user.username,
        shared=body.shared,
        panels=[p.model_dump() for p in body.panels],
    )
    session.add(row)
    session.commit()
    return {"id": row.id, "title": row.title}


@router.put("/{dash_id}")
def update_dashboard(
    dash_id: str,
    body: DashboardBody,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(DashboardRow, dash_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Dashboard not found")
    if row.owner != user.username and user.role != Role.admin:
        raise HTTPException(status_code=403, detail="Only the dashboard owner can edit it")
    row.title = _ensure_unique_title(session, row.owner, body.title, exclude_id=dash_id)
    row.shared = body.shared
    row.panels = [p.model_dump() for p in body.panels]
    session.commit()
    return {"id": row.id, "title": row.title}
