from sentinel.approvals.requests import Request
from sentinel.correlate.engine import Problem
from sentinel.inventory.loader import Inventory
from sentinel.itsm.models import IncidentDraft
from sentinel.itsm.servicenow import ItsmUnavailable, ServiceNow
from sentinel.stores.logs import LogLine


def draft_incidents(
    problem: Problem,
    inventory: Inventory,
    logs: list[LogLine],
    snapshot_png: bytes,
    internal_group: str = "sentinel-ops",
) -> tuple[IncidentDraft, IncidentDraft]:
    """Create paired internal and owner incident drafts for a Problem."""
    comp = inventory.components.get(problem.root)
    app_id = problem.root.split("/", 1)[0]
    app_file = inventory.apps.get(app_id)
    ci = (comp.snow_ci if comp else None) or (app_file.snow_ci if app_file else problem.root)
    owner_group = comp.owner_group if comp else (app_file.owner_group if app_file else internal_group)

    log_excerpt = "\n".join(f"[{l.level}] {l.message}" for l in logs[:10])
    body = (
        f"Problem {problem.id}\n"
        f"Root: {problem.root} ({problem.layer})\n"
        f"Started: {problem.started_at.isoformat()}\n"
        f"Affected apps: {', '.join(problem.affected_apps)}\n"
        f"Likely change: {problem.likely_change or 'None'}\n\n"
        f"Key logs:\n{log_excerpt}"
    )

    internal = IncidentDraft(
        short_description=f"[SENTINEL] Impact on {', '.join(problem.affected_apps)} (root {problem.root})",
        description=body,
        assignment_group=internal_group,
        cmdb_ci=ci,
        priority=2,
    )
    owner = IncidentDraft(
        short_description=f"[SENTINEL] {problem.root} {problem.layer} issue",
        description=body,
        assignment_group=owner_group,
        cmdb_ci=ci,
        priority=2,
    )
    return internal, owner


def send_approved_incident_request(
    req: Request,
    snow: ServiceNow,
    snapshot_png: bytes | None = None,
) -> Request:
    """Send an approved incident request to ServiceNow; stays 'approved' if ServiceNow is down."""
    if req.state != "approved":
        return req

    if "internal" not in req.subject or "owner" not in req.subject:
        single_d = IncidentDraft(
            short_description=str(req.subject.get("short_description", "SENTINEL incident")),
            description=str(req.subject.get("description", req.subject.get("short_description", ""))),
            assignment_group=str(req.subject.get("assignment_group", "sentinel-ops")),
            cmdb_ci=str(req.subject.get("cmdb_ci", "")),
            priority=req.priority or 2,
            correlation_id=f"{req.id}-internal",
        )
        try:
            inc = snow.create_incident(single_d)
        except ItsmUnavailable:
            return req
        new_subj = {**req.subject, "incident_number": inc.number, "incident_sys_id": inc.sys_id}
        return Request(
            id=req.id,
            kind=req.kind,
            subject=new_subj,
            priority=req.priority,
            risk=req.risk,
            requested_by=req.requested_by,
            state="sent",
            approvals=req.approvals,
            emergency=req.emergency,
        )

    internal_d = IncidentDraft(**{**req.subject["internal"], "correlation_id": f"{req.id}-internal"})
    owner_d = IncidentDraft(**{**req.subject["owner"], "correlation_id": f"{req.id}-owner"})

    try:
        existing_open = snow.open_incident_for(owner_d.cmdb_ci)
        parent = snow.create_incident(internal_d)
        if existing_open is not None:
            snow.add_work_note(existing_open, f"Related SENTINEL problem: {owner_d.description}")
        else:
            child = snow.create_incident(owner_d)
            snow.link(parent, child)
        if snapshot_png:
            snow.attach(parent, "chart.png", snapshot_png)
    except ItsmUnavailable:
        return req

    new_subj = {**req.subject, "incident_number": parent.number, "incident_sys_id": parent.sys_id}
    return Request(
        id=req.id,
        kind=req.kind,
        subject=new_subj,
        priority=req.priority,
        risk=req.risk,
        requested_by=req.requested_by,
        state="sent",
        approvals=req.approvals,
        emergency=req.emergency,
    )
