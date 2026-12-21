"""Shared types and helpers for synthetic journey steps."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import subprocess
import time
from typing import Any, Literal

import httpx

StepState = Literal["ok", "failed", "timeout", "not_configured", "auth_failed"]


@dataclass
class StepResult:
    ok: bool
    state: StepState
    duration_ms: float
    detail: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)
    screenshot_png: bytes | None = None


@dataclass
class StepContext:
    http: httpx.Client | None = None
    get_secret: Callable[[str], str] | None = None
    clock: Callable[[], float] = time.monotonic
    timeout_s: float = 30.0
    screenshots_dir: Path | None = None
    run_id: str = "run"
    step_id: str = "step"
    subprocess_run: Callable[..., subprocess.CompletedProcess] = subprocess.run
    playwright_factory: Callable[[], Any] | None = None
    sleep: Callable[[float], None] = time.sleep

    def auth_from_secret(self, secret_name: str | None) -> tuple[dict[str, str], tuple[str, str] | None] | None:
        """Return (headers, basic_auth) or None if secret_name is set but missing."""
        if not secret_name:
            return {}, None
        if self.get_secret is None:
            return None
        try:
            val = self.get_secret(secret_name)
        except Exception:
            return None
        if not val:
            return None
        if ":" in val:
            u, p = val.split(":", 1)
            return {}, (u, p)
        return {"Authorization": f"Bearer {val}"}, None
