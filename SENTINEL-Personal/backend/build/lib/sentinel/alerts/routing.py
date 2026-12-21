"""Owner-group alert routing and runbook URL resolution."""
from __future__ import annotations

from typing import Any


def _owner_group_for(component_id: str, inv: Any) -> str | None:
    if inv is None:
        return None
    if component_id.startswith("shared/"):
        sid = component_id.split("/", 1)[1]
        sh = getattr(inv, "shared", {}).get(sid)
        return getattr(sh, "owner_group", None) if sh else None
    comp = getattr(inv, "components", {}).get(component_id)
    if comp is not None and getattr(comp, "owner_group", None):
        return str(comp.owner_group)
    app_id = component_id.split("/", 1)[0].removeprefix("app:")
    app_file = getattr(inv, "apps", {}).get(app_id)
    if app_file is not None and getattr(app_file, "owner_group", None):
        return str(app_file.owner_group)
    return None


def recipients_for(alert: Any, rule: Any, inv: Any) -> list[str]:
    """Combine `rule.notify` with the owning team's emails from `teams.yaml`, preserving order."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(addr: str | None) -> None:
        if not addr:
            return
        clean = addr.strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)

    for addr in getattr(rule, "notify", None) or ():
        _add(str(addr))

    owner = _owner_group_for(getattr(alert, "component_id", ""), inv)
    if owner and inv is not None:
        team = getattr(inv, "teams", {}).get(owner)
        if team is not None:
            for email in getattr(team, "emails", None) or ():
                _add(str(email))
            rota = getattr(team, "oncall_rota", "")
            if "@" in rota:
                _add(rota)
    return out


def resolve_runbook(rule_runbook: str | None, component_id: str, inv: Any) -> str | None:
    """Resolve runbook URL by precedence: rule > component > app > team."""
    if rule_runbook and str(rule_runbook).strip():
        return str(rule_runbook).strip()
    if inv is None:
        return None
    comp = getattr(inv, "components", {}).get(component_id)
    if comp is not None and getattr(comp, "runbook", ""):
        return str(comp.runbook).strip()
    app_id = component_id.split("/", 1)[0].removeprefix("app:")
    app_file = getattr(inv, "apps", {}).get(app_id)
    if app_file is not None and getattr(app_file, "runbook", ""):
        return str(app_file.runbook).strip()
    owner = _owner_group_for(component_id, inv)
    if owner:
        team = getattr(inv, "teams", {}).get(owner)
        if team is not None and getattr(team, "runbook", ""):
            return str(team.runbook).strip()
    return None
