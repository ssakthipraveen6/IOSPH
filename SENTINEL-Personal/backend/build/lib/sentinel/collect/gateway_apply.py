"""Keep this VM's gateway config in step with the inventory and the admin switches.

When a log rule, app or database is switched off on the Features page, the gateway
must stop collecting it. The worker renders the config on every node, and when it
differs from the file on disk it:

1. writes ``gateway.yaml.new``,
2. validates it with ``otelcol-contrib validate`` when the binary is present,
3. keeps the old file as ``gateway.yaml.prev`` and swaps the new one in,
4. restarts the gateway service.

A config that fails validation is never swapped in; the running gateway keeps its
current config and the failure is logged and reported as a metric.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
import os
import re
from pathlib import Path
import subprocess
from typing import Any, Callable

from sentinel.collect.gateway_config import render_gateway_config

logger = logging.getLogger(__name__)

Runner = Callable[..., Any]


@dataclass
class ApplyResult:
    state: str  # not_installed | unchanged | applied | invalid | restart_failed
    config_hash: str
    detail: str = ""


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def apply_gateway_config(
    inventory: Any,
    settings: Any,
    switches: Any,
    run: Runner = subprocess.run,
) -> ApplyResult:
    target = Path(settings.gateway_config_path)
    if not target.parent.is_dir():
        # Not a SENTINEL server (dev machine, test run): the installer creates this folder.
        return ApplyResult("not_installed", "", f"{target.parent} does not exist")
    rendered = render_gateway_config(inventory, settings, switches=switches)
    new_hash = _hash(rendered)
    current = target.read_text(encoding="utf-8") if target.exists() else None
    if current == rendered:
        return ApplyResult("unchanged", new_hash)

    staged = target.with_name(target.name + ".new")
    staged.write_text(rendered, encoding="utf-8")

    otelcol = str(getattr(settings, "otelcol_bin", "") or "")
    if otelcol and Path(otelcol).exists():
        # The worker does not hold the gateway's secrets; validation only needs each
        # ${env:NAME} to be set, so it gets a placeholder (never a real value).
        names = set(re.findall(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}", rendered))
        env = {**os.environ, **{n: "validate-placeholder" for n in names}}
        res = run([otelcol, "validate", f"--config={staged}"], capture_output=True, text=True, timeout=60, env=env)
        if res.returncode != 0:
            detail = (res.stderr or res.stdout or "").strip()[-2000:]
            logger.error("New gateway config failed validation, keeping the running one: %s", detail)
            return ApplyResult("invalid", new_hash, detail)

    if current is not None:
        target.with_name(target.name + ".prev").write_text(current, encoding="utf-8")
    os.replace(staged, target)
    logger.info("Gateway config changed (hash %s), restarting the gateway", new_hash)

    cmd = list(getattr(settings, "gateway_restart_command", []) or [])
    if not cmd:
        return ApplyResult("applied", new_hash, "no restart command set")
    try:
        res = run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as exc:  # command missing, timeout
        logger.error("Gateway restart failed: %s", exc)
        return ApplyResult("restart_failed", new_hash, str(exc))
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or "").strip()[-2000:]
        logger.error("Gateway restart failed: %s", detail)
        return ApplyResult("restart_failed", new_hash, detail)
    return ApplyResult("applied", new_hash)
