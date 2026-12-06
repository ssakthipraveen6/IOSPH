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
    from sentinel.envscope import current_env

    if current_env.get() == "stg_demo" and inv.apps.get("demo-jenkins") is not None:
        metrics = request.app.state.metrics
        by_name = metrics.instant_by_name([
            "jenkins_queue_length",
            "jenkins_queue_oldest_wait_seconds",
            "jenkins_busy_executors",
            "jenkins_build_failure_rate",
        ])
        q_len = int(sum(s.value for s in by_name.get("jenkins_queue_length", [])))
        wait_s = int(max((s.value for s in by_name.get("jenkins_queue_oldest_wait_seconds", [])), default=0))
        busy = int(sum(s.value for s in by_name.get("jenkins_busy_executors", [])))
        fail_vals = [s.value for s in by_name.get("jenkins_build_failure_rate", [])]
        succ = round(100.0 - (sum(fail_vals) / len(fail_vals)), 1) if fail_vals else 0.0
        demo_app = inv.apps["demo-jenkins"]
        return {
            "demo": True,
            "kpis": {
                "controllers_up": len([c for c in demo_app.components if c.kind == "server"]),
                "executors_busy": busy,
                "build_queue": q_len,
                "oldest_wait_s": wait_s,
                "success_pct": succ,
            },
            "controllers": [
                {"id": c.id, "name": c.name, "state": "ok", "queue": q_len, "busy_executors": busy}
                for c in demo_app.components
                if c.kind == "server"
            ],
            "node_groups": [
                {"id": g.id, "name": g.name, "expected": g.expected_count, "role": g.role}
                for g in demo_app.node_groups
            ],
        }

    from sentinel.api.infra import app_id_for_pack

    app_id = app_id_for_pack(inv, "jenkins")
    if app_id is None:
        raise HTTPException(status_code=404, detail="no app with pack: jenkins in the inventory")
    app = inv.apps[app_id]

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
