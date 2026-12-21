from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import JSON, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.inventory.graph import DependencyGraph
from sentinel.inventory.loader import Inventory


@dataclass
class MaintenanceWindow:
    """Scheduled or Change-derived maintenance window."""

    id: str
    scope: dict[str, str] = field(default_factory=dict)
    start: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    end: datetime | None = None
    reason: str = ""
    created_by: str = ""
    components: set[str] | None = None


class MaintenanceWindowRow(Base):
    """PostgreSQL storage for manual maintenance windows."""

    __tablename__ = "maintenance_windows"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    scope: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"), default=dict)
    start: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    end: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


def is_in_maintenance(component_id: str, windows: list[MaintenanceWindow]) -> bool:
    """Return True if component_id is covered by any active maintenance window."""
    app_id = component_id.split("/", 1)[0]
    for w in windows:
        if w.components is not None and component_id in w.components:
            return True
        if w.scope.get("component") == component_id:
            return True
        if w.scope.get("app") == app_id:
            return True
    return False


CHANGE_ACTIVE_STATES = {"Implement", "Review", "Closed"}


def active_windows(
    now: datetime,
    inventory: Inventory | None = None,
    graph: DependencyGraph | None = None,
    manual: list[MaintenanceWindow] | None = None,
    changes: list[Any] | None = None,
) -> list[MaintenanceWindow]:
    """Return active manual and ServiceNow-change-derived maintenance windows."""
    windows: list[MaintenanceWindow] = []
    for w in manual or []:
        if w.start <= now and (w.end is None or now <= w.end):
            windows.append(w)

    if changes and inventory and graph:
        for chg in changes:
            if chg.state not in CHANGE_ACTIVE_STATES:
                continue
            start = chg.actual_start or chg.planned_start
            if start is None or now < start:
                continue
            end = chg.closed_at + timedelta(minutes=30) if chg.closed_at else None
            if end is not None and now > end:
                continue
            direct = {cid for cid, comp in inventory.components.items() if comp.snow_ci == chg.ci}
            impacted = set(direct)
            for cid in direct:
                impacted |= {x for x in graph.impacted(cid) if not x.startswith("app:")}
            if impacted:
                windows.append(
                    MaintenanceWindow(
                        id=f"chg:{chg.number}",
                        scope={"ci": chg.ci},
                        start=start,
                        end=end,
                        reason=chg.short_description,
                        created_by="servicenow",
                        components=impacted,
                    )
                )
    return windows
