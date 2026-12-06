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

    return {
        "type": tpl.get("type", "ssh"),
        "target": target,
        "risk": tpl.get("risk", "normal"),
        "steps": list(tpl.get("steps") or []),
    }
