"""Jenkins operations screen API (GET /api/apps/jenkins/ops)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.net import make_client
from sentinel.packs.jenkins.tab import fetch_jenkins_ops
from sentinel.secrets import SecretMissing, get_secret
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/apps/jenkins", tags=["jenkins"])


@router.get("/ops")
def get_jenkins_ops(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    sw = switches_for_request(request)
    if not sw.is_on("view", "jenkins-ops"):
        raise HTTPException(status_code=403, detail="jenkins-ops view is switched off")

    inv = request.app.state.inventory_store.current
    app = inv.apps.get("jenkins")
    if app is None:
        raise HTTPException(status_code=404, detail="jenkins app not found in inventory")

    try:
        with make_client(request.app.state.settings, timeout=10.0) as http:
            return fetch_jenkins_ops(
                app,
                http,
                get_secret,
                metrics=request.app.state.metrics,
                session=session,
            )
    except SecretMissing as exc:
        raise HTTPException(status_code=503, detail=f"Jenkins API token is not available: {exc}") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=f"Jenkins operations are not available: {exc}") from exc
