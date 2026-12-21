"""Action templates & diagnostic-first multi-step runbook expansion (Step 7 / D4 + C1)."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import yaml

_UNSAFE_PARAM = re.compile(r"[;&|`$]|\.\.|[\r\n]")


def load_action_templates(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else {}


def expand_template(
    template_id: str,
    params: dict[str, str],
    templates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Expand an action template and validate all parameters against allowed patterns."""
    tpl = templates.get(template_id)
    if tpl is None:
        raise ValueError(f"Unknown action template '{template_id}'")

    param_specs = tpl.get("params") or {}
    missing = sorted(set(param_specs) - set(params))
    if missing:
        raise ValueError(f"Missing params for template '{template_id}': {', '.join(missing)}")
    extra = sorted(set(params) - set(param_specs))
    if extra:
        raise ValueError(f"Unknown params for template '{template_id}': {', '.join(extra)}")
    for pname, val in params.items():
        sval = str(val)
        if _UNSAFE_PARAM.search(sval):
            raise ValueError(f"Unsafe characters in param '{pname}': {sval!r}")
        pat = param_specs.get(pname)
        if pat and not re.fullmatch(pat, sval):
            raise ValueError(f"Param '{pname}' value {sval!r} does not match pattern {pat!r}")

    target = str(tpl.get("target", ""))
    for k, v in params.items():
        target = target.replace(f"{{{k}}}", str(v))
    if re.search(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}", target):
        raise ValueError(f"Template '{template_id}' target still has an unfilled parameter: {target!r}")
    ttype = tpl.get("type", "ssh")
    if ttype not in ("jenkins", "winrm", "ssh", "profile"):
        raise ValueError(f"Template '{template_id}' has unknown type {ttype!r}")

    return {
        "type": ttype,
        "target": target,
        "risk": tpl.get("risk", "normal"),
        "steps": list(tpl.get("steps") or []),
    }


def resolve_fix_action(action: Any, templates: dict[str, dict[str, Any]]) -> Any:
    """Return the action ready to run: a template-based action gets its type, target and risk.

    Plain actions are returned unchanged. Raises ValueError when the template is unknown or
    its params are missing, unknown or unsafe.
    """
    tid = getattr(action, "template", None)
    if not tid:
        return action
    expanded = expand_template(tid, dict(getattr(action, "params", {}) or {}), templates)
    risk = expanded["risk"] if expanded["risk"] in ("low", "normal") else "normal"
    return action.model_copy(update={"type": expanded["type"], "target": expanded["target"], "risk": risk, "template": None})
