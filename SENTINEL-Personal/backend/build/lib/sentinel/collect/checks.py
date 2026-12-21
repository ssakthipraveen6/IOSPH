from collections.abc import Callable
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Literal

from sentinel.inventory.models import Component
from sentinel.secrets import get_secret as default_get_secret


@dataclass
class CheckResult:
    """Result of executing a custom Python health check."""

    status: Literal["ok", "warning", "critical"]
    message: str
    metrics: dict[str, float]
    duration_ms: float


def run_check(
    component: Component,
    path: Path,
    get_secret: Callable[[str], str] = default_get_secret,
    timeout_s: int = 60,
) -> CheckResult:
    """Execute a custom check script in a subprocess with timeout and JSON parsing."""
    env = os.environ.copy()
    env["SENTINEL_CHECK_TARGET"] = component.hosts[0] if component.hosts else component.name
    if component.secret:
        env["SENTINEL_CHECK_SECRET"] = get_secret(component.secret)

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, str(path)],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return CheckResult(
            status="critical",
            message="check timed out",
            metrics={},
            duration_ms=(time.perf_counter() - t0) * 1000.0,
        )

    duration_ms = (time.perf_counter() - t0) * 1000.0
    try:
        payload = json.loads(proc.stdout.strip())
        status = payload["status"]
        if status not in ("ok", "warning", "critical"):
            raise ValueError("invalid status")
        return CheckResult(
            status=status,
            message=str(payload.get("message", "")),
            metrics={k: float(v) for k, v in (payload.get("metrics") or {}).items()},
            duration_ms=duration_ms,
        )
    except (ValueError, KeyError, TypeError):
        return CheckResult(
            status="critical",
            message="check output is not valid JSON",
            metrics={},
            duration_ms=duration_ms,
        )
