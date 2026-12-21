from pathlib import Path
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine, Text, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.actions.executors import ActionNotAllowed
from sentinel.approvals.requests import Request
from sentinel.db import Base, UtcDateTime
from sentinel.inventory.loader import Inventory, InventoryStore


class ActionRunRow(Base):
    """Persisted execution record of an approved fix action."""

    __tablename__ = "action_runs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    request_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    component_id: Mapped[str] = mapped_column(Text, nullable=False)
    action_id: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    output_tail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    run_by: Mapped[str] = mapped_column(Text, nullable=False)


BREAKER_RESET = "fix.breaker_reset"


def _breaker_key(component_id: str, action_id: str) -> str:
    return f"{component_id}:{action_id}"


class TooManyRuns(RuntimeError):
    """Raised when a fix action hits the 3-runs-per-hour circuit breaker."""


@dataclass
class ActionRun:
    state: str
    output_tail: str
    started_at: datetime
    ended_at: datetime


class ActionRunner:
    """Executes approved allow-listed fix actions with a 3/hour circuit breaker."""

    def __init__(
        self,
        inventory: Inventory | InventoryStore,
        executors: dict[str, Any],
        clock: Callable[[], datetime] | None = None,
        engine: Engine | None = None,
        templates_path: "Path | None" = None,
    ) -> None:
        self._inventory_or_store = inventory
        self.templates_path = templates_path
        self.executors = executors
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.engine = engine
        self._runs: dict[tuple[str, str], list[datetime]] = defaultdict(list)

    @property
    def inventory(self) -> Inventory:
        if isinstance(self._inventory_or_store, InventoryStore):
            return self._inventory_or_store.current
        return self._inventory_or_store

    def reset_breaker(self, component_id: str, action_id: str, actor: str = "system") -> None:
        """Let a fix run again before the hour is up. Runs before the reset stop counting."""
        self._runs.pop((component_id, action_id), None)
        if self.engine is not None:
            from sentinel.audit import record

            with Session(self.engine) as s:
                record(s, actor, BREAKER_RESET, _breaker_key(component_id, action_id), {})
                s.commit()

    def _last_reset(self, s: Session, component_id: str, action_id: str) -> datetime | None:
        from sentinel.audit import AuditEvent

        return s.scalar(
            select(func.max(AuditEvent.at)).where(
                AuditEvent.action == BREAKER_RESET, AuditEvent.target == _breaker_key(component_id, action_id)
            )
        )

    def validate_and_check_breaker(self, req: Request) -> tuple[Any, Any, str]:
        if req.state != "approved":
            raise ActionNotAllowed("Request must be approved before execution")

        cid = req.subject.get("component_id", "")
        action_id = req.subject.get("action_id", "")
        from sentinel.demo.guard import DemoActionBlocked, is_demo_id

        if is_demo_id(cid) or is_demo_id(action_id):
            raise DemoActionBlocked("Demo item: not run")
        inv = self.inventory
        comp = inv.components.get(cid)
        if comp is None or action_id not in comp.fix_actions:
            raise ActionNotAllowed(f"Action '{action_id}' is not allowed on '{cid}'")

        app_id = cid.split("/", 1)[0]
        app_file = inv.apps.get(app_id)
        action = next((f for f in app_file.fix_actions if f.id == action_id), None) if app_file else None
        if action is None:
            raise ActionNotAllowed(f"FixAction '{action_id}' not found in YAML")
        if action.template:
            from sentinel.inventory.action_templates import load_action_templates, resolve_fix_action

            templates = load_action_templates(self.templates_path) if self.templates_path is not None else {}
            try:
                action = resolve_fix_action(action, templates)
            except ValueError as exc:
                raise ActionNotAllowed(str(exc)) from exc

        now = self._clock()
        cutoff = now - timedelta(hours=1)
        if self.engine is not None:
            with Session(self.engine) as s:
                reset_at = self._last_reset(s, cid, action_id)
                if reset_at is not None and reset_at > cutoff:
                    cutoff = reset_at
                rows = s.scalars(
                    select(ActionRunRow).where(
                        ActionRunRow.component_id == cid,
                        ActionRunRow.action_id == action_id,
                        ActionRunRow.started_at >= cutoff,
                        ActionRunRow.state.notin_(["not_configured", "refused"]),
                    )
                ).all()
                if len(rows) >= 3:
                    raise TooManyRuns("Too many runs of this fix in the last hour. Ask an Admin to reset.")
        else:
            history = [t for t in self._runs[(cid, action_id)] if t >= cutoff]
            self._runs[(cid, action_id)] = history
            if len(history) >= 3:
                raise TooManyRuns("Too many runs of this fix in the last hour. Ask an Admin to reset.")

        executor = self.executors.get(action.type)
        if executor is None:
            if action.type == "jenkins":
                raise ActionNotAllowed(
                    "Jenkins is not set up for fix actions: set SENTINEL_JENKINS_URL "
                    "(and the Jenkins user/token secrets) in sentinel.env, then restart the API."
                )
            raise ActionNotAllowed(f"No executor for type '{action.type}'")

        host = comp.hosts[0] if comp.hosts else cid
        return action, executor, host

    def run(self, req: Request) -> ActionRun:
        action, executor, host = self.validate_and_check_breaker(req)
        cid = req.subject.get("component_id", "")
        action_id = req.subject.get("action_id", "")
        from sentinel.demo.guard import DemoActionBlocked, is_demo_id

        if is_demo_id(cid) or is_demo_id(action_id):
            raise DemoActionBlocked("Demo item: not run")
        now = self._clock()
        if self.engine is None:
            self._runs[(cid, action_id)].append(now)

        started = self._clock()
        state, tail = executor.execute(action, host, req.id)
        ended = self._clock()
        return ActionRun(state=state, output_tail=tail, started_at=started, ended_at=ended)
