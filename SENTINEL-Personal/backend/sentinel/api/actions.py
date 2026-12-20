from datetime import datetime, timezone
import threading
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request as FastAPIRequest
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.actions.executors import JenkinsExecutor, SshExecutor, WinRmExecutor
from sentinel.actions.runner import ActionNotAllowed, ActionRunRow, ActionRunner, TooManyRuns
from sentinel.demo.guard import DemoActionBlocked
from sentinel.approvals.requests import Approval, Request, RequestRow
from sentinel.audit import record
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.db import get_session
from sentinel.errors import NotConfigured
from sentinel.inventory.loader import InventoryStore
from sentinel.secrets import get_secret
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/actions", tags=["actions"])


def _templates_path(request: FastAPIRequest):
    from pathlib import Path

    return Path(request.app.state.settings.inventory_dir) / "action-templates.yaml"


def _resolved(fa, request: FastAPIRequest):
    """The fix action with a template's type/target/risk filled in (unchanged when not a template)."""
    if not getattr(fa, "template", None):
        return fa
    from sentinel.inventory.action_templates import load_action_templates, resolve_fix_action

    return resolve_fix_action(fa, load_action_templates(_templates_path(request)))


@router.get("/catalogue")
def list_action_catalogue(
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    """List enabled fix actions declared on enabled components."""
    store: InventoryStore = request.app.state.inventory_store
    inv = store.current
    sw = switches_for_request(request)
    items: list[dict] = []
    for comp_id, comp in sorted(inv.components.items()):
        app_id = comp_id.split("/", 1)[0]
        if not sw.is_on("app", app_id) or not sw.is_on("component", comp_id):
            continue
        app_file = inv.apps.get(app_id)
        fa_by_id = {f.id: f for f in (app_file.fix_actions if app_file else [])}
        for action_id in comp.fix_actions:
            fa = fa_by_id.get(action_id)
            if fa is None:
                continue
            try:
                fa = _resolved(fa, request)
            except ValueError:
                continue  # a broken template reference is reported by setup-check, not offered here
            items.append(
                {
                    "component_id": comp_id,
                    "app": app_id,
                    "action_id": fa.id,
                    "title": fa.title,
                    "type": fa.type,
                    "risk": fa.risk,
                    "target": fa.target,
                }
            )
    from pathlib import Path
    from sentinel.inventory.action_templates import load_action_templates

    templates = load_action_templates(Path(request.app.state.settings.inventory_dir) / "action-templates.yaml")
    for tid, tpl in sorted(templates.items()):
        items.append(
            {
                "component_id": f"template/{tid}",
                "app": "platform",
                "action_id": tid,
                "title": tpl.get("title", tid),
                "type": tpl.get("type", "ssh"),
                "risk": tpl.get("risk", "low"),
                "target": tpl.get("target", ""),
                "template": True,
                "requestable": False,
                "params": tpl.get("params") or {},
            }
        )
    return {"actions": items}


class FixRequestBody(BaseModel):
    component_id: str
    action_id: str


@router.post("/request")
def request_fix(
    body: FixRequestBody,
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    subject: dict = {"component_id": body.component_id, "action_id": body.action_id}
    if body.component_id.startswith("template/"):
        # Templates are a library: they run only when a component's fix action references them
        # (template: <id> with params fixed in the app YAML), so every run has a known host.
        raise HTTPException(
            status_code=422,
            detail="A template cannot be requested on its own. Reference it from an app's fix_actions "
            "(template: <id>, params: {...}) and add that action to a component.",
        )
    comp = store.current.components.get(body.component_id)
    if comp is None or body.action_id not in comp.fix_actions:
        raise HTTPException(status_code=403, detail="Action not allowed for this component")

    app_id = body.component_id.split("/", 1)[0]
    app_file = store.current.apps.get(app_id)
    fa = next((f for f in app_file.fix_actions if f.id == body.action_id), None) if app_file else None
    if fa is not None and fa.template:
        try:
            fa = _resolved(fa, request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        subject["target"] = fa.target
    risk = fa.risk if fa else "normal"
    if fa is not None and fa.rollback:
        subject["rollback"] = fa.rollback  # shown on the approval card

    # One open request per component and action: a second click returns the pending one.
    pending = session.scalars(
        select(RequestRow).where(RequestRow.kind == "fix_action", RequestRow.state.in_(("pending", "approved")))
    ).all()
    for existing in pending:
        subj = existing.subject or {}
        if subj.get("component_id") == body.component_id and subj.get("action_id") == body.action_id and subj.get("target") == subject.get("target"):
            return {"id": existing.id, "state": existing.state, "duplicate": True}

    req_id = str(uuid.uuid4())
    row = RequestRow(
        id=req_id,
        kind="fix_action",
        subject=subject,
        priority=None,
        risk=risk,
        requested_by=user.username,
        state="pending",
    )
    session.add(row)
    session.commit()
    audit_detail: dict = {"action": body.action_id, "request_id": req_id}
    if "target" in subject:
        audit_detail["target"] = subject["target"]
    record(session, user.username, "fix_action.request", body.component_id, audit_detail)
    summary = f"{body.action_id} on {subject.get('target') or body.component_id} (asked by {user.username})"
    _post_approval_card(request.app.state.settings, req_id, "fix_action", summary, body.component_id)
    return {"id": req_id, "state": "pending", **({"target": subject["target"]} if "target" in subject else {})}


def _post_approval_card(settings, req_id: str, kind: str, summary: str, component_id: str) -> None:
    """Slack/Teams card with Approve / Reject buttons (no-op when ChatOps is off)."""
    if not getattr(settings, "chatops_enabled", False):
        return
    from sentinel.notify.chat_send import build_approval_card, post_chat_card_async

    app = component_id.split("/", 1)[0]
    card = build_approval_card(getattr(settings, "chatops_provider", "slack"), req_id, kind, summary, app, public_url=getattr(settings, "public_url", "") or "")
    post_chat_card_async(settings, card, app)


@router.post("/breaker/reset")
def reset_breaker(
    body: FixRequestBody,
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.admin)),
) -> dict:
    """Admin only: clear the three-runs-per-hour limit for one fix on one component."""
    comp = request.app.state.inventory_store.current.components.get(body.component_id)
    if comp is None or body.action_id not in comp.fix_actions:
        raise HTTPException(status_code=404, detail="No such fix action on this component")
    _get_runner(request).reset_breaker(body.component_id, body.action_id, actor=user.username)
    return {"reset": True}


def _get_runner(request: FastAPIRequest) -> ActionRunner:
    runner = getattr(request.app.state, "action_runner", None)
    custom_execs = getattr(request.app.state, "action_executors", None)
    if runner is not None:
        if custom_execs is not None:
            runner.executors = custom_execs
        return runner
    store: InventoryStore = request.app.state.inventory_store
    executors = custom_execs
    if executors is None:
        settings = request.app.state.settings
        winrm_user = get_secret(settings.winrm_user_secret) if settings.winrm_user_secret else ""
        winrm_pw = get_secret(settings.winrm_password_secret) if settings.winrm_password_secret else ""
        ssh_user = get_secret(settings.ssh_user_secret) if settings.ssh_user_secret else ""
        ssh_pw = get_secret(settings.ssh_password_secret) if settings.ssh_password_secret else ""
        executors = {
            "winrm": WinRmExecutor(
                winrm_user,
                winrm_pw,
                inventory_dir=settings.inventory_dir,
                transport=settings.winrm_transport,
                https=settings.winrm_https,
                ca_bundle=settings.winrm_ca_bundle,
            ),
            "ssh": SshExecutor(
                ssh_user,
                ssh_pw,
                key_path=settings.ssh_key_path,
                known_hosts=settings.ssh_known_hosts,
                inventory_dir=settings.inventory_dir,
            ),
        }
        if settings.jenkins_url:
            j_user = get_secret(settings.jenkins_user_secret) if settings.jenkins_user_secret else ""
            j_tok = get_secret(settings.jenkins_token_secret) if settings.jenkins_token_secret else ""
            executors["jenkins"] = JenkinsExecutor(settings.jenkins_url, j_user, j_tok)
    runner = ActionRunner(store, executors, engine=request.app.state.engine, templates_path=_templates_path(request))
    request.app.state.action_runner = runner
    return runner


def _run_in_background(
    engine,
    runner: ActionRunner,
    req_id: str,
    run_id: str,
    action,
    executor,
    host: str,
) -> None:
    try:
        state, tail = executor.execute(action, host, req_id)
    except NotConfigured as exc:
        state, tail = "not_configured", str(exc)
    except (ActionNotAllowed, DemoActionBlocked) as exc:
        state, tail = "refused", str(exc)
    except Exception as exc:
        state, tail = "failed", str(exc)

    ended = datetime.now(timezone.utc)
    with Session(engine) as s:
        run_row = s.get(ActionRunRow, run_id)
        if run_row is not None:
            run_row.state = state
            run_row.output_tail = tail
            run_row.ended_at = ended
        req_row = s.get(RequestRow, req_id)
        if req_row is not None:
            req_row.state = state if state != "refused" else "failed"
            subj = dict(req_row.subject or {})
            subj["last_run_state"] = state
            subj["output_tail"] = tail
            if state == "done":
                from sentinel.actions.verify import pending_verify

                pv = pending_verify(action, ended)
                if pv is not None:
                    subj["verify"] = pv
            req_row.subject = subj
        s.commit()


@router.post("/{request_id}/run")
def run_fix(
    request_id: str,
    request: FastAPIRequest,
    user: SessionUser = Depends(require_role(Role.operator)),
    session: Session = Depends(get_session),
):
    row = session.get(RequestRow, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if row.state in ("running", "done", "failed", "timed_out", "not_configured"):
        raise HTTPException(status_code=409, detail="Already run. Request a new fix.")
    if row.state != "approved":
        raise HTTPException(status_code=403, detail="Request must be approved before execution")

    approvals = [
        Approval(by=a["by"], role=a["role"], at=datetime.fromisoformat(a["at"]))
        for a in (row.approvals or [])
    ]
    req_dc = Request(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        subject=row.subject or {},
        priority=row.priority,
        risk=row.risk,  # type: ignore[arg-type]
        requested_by=row.requested_by,
        state=row.state,  # type: ignore[arg-type]
        approvals=approvals,
        emergency=row.emergency,
    )
    runner = _get_runner(request)
    try:
        action, executor, host = runner.validate_and_check_breaker(req_dc)
    except (ActionNotAllowed, DemoActionBlocked) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except TooManyRuns as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    cid = str((row.subject or {}).get("component_id", ""))
    action_id = str((row.subject or {}).get("action_id", ""))
    session.add(
        ActionRunRow(
            id=run_id,
            request_id=request_id,
            component_id=cid,
            action_id=action_id,
            state="running",
            output_tail="",
            started_at=now,
            ended_at=now,
            run_by=user.username,
        )
    )
    row.state = "running"
    session.commit()
    record(session, user.username, "fix_action.run", cid, {"request_id": request_id, "run_id": run_id, "state": "running"})

    t = threading.Thread(
        target=_run_in_background,
        args=(request.app.state.engine, runner, request_id, run_id, action, executor, host),
        daemon=True,
    )
    t.start()
    return JSONResponse(status_code=202, content={"run_id": run_id, "id": run_id, "state": "running"})


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    _user: SessionUser = Depends(require_role(Role.viewer)),
    session: Session = Depends(get_session),
) -> dict:
    row = session.get(ActionRunRow, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Run not found")
    tail_lines = "\n".join((row.output_tail or "").splitlines()[-200:])
    return {
        "id": row.id,
        "request_id": row.request_id,
        "state": row.state,
        "output_tail": tail_lines,
        "started_at": row.started_at.isoformat(),
        "ended_at": row.ended_at.isoformat(),
    }
