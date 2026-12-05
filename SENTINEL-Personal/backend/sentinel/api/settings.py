from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.doctor import run as run_doctor
from sentinel.settings_store import load_all_settings, save_section

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
def get_settings(
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return load_all_settings(session)


@router.put("")
def update_settings(
    payload: dict[str, dict[str, Any]],
    user: SessionUser = Depends(require_role(Role.admin)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    for section, data in payload.items():
        diff = save_section(session, section, data)
        record(session, user.username, "settings.change", section, diff)
    return load_all_settings(session)


@router.post("/preflight")
def preflight(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.admin)),
) -> dict:
    checks = run_doctor(request.app.state.settings, request.app.state.inventory_store.current)
    return {"results": [asdict(r) for r in checks]}
