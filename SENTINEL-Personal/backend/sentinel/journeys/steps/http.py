"""HTTP journey step."""
from __future__ import annotations

import httpx

from sentinel.journeys.steps import StepContext, StepResult


def run(step: dict, ctx: StepContext) -> StepResult:
    t0 = ctx.clock()
    url = step.get("url")
    if not url or ctx.http is None:
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing url or http client")

    auth_res = ctx.auth_from_secret(step.get("secret"))
    if auth_res is None:
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing credential")
    headers, auth = auth_res

    method = str(step.get("method", "GET")).upper()
    expected = int(step.get("expect_status", 200))
    timeout = float(step.get("timeout_seconds", ctx.timeout_s))
    try:
        resp = ctx.http.request(method, url, headers=headers, auth=auth, timeout=timeout)
        dur = round((ctx.clock() - t0) * 1000.0, 2)
        if resp.status_code in (401, 403):
            return StepResult(ok=False, state="auth_failed", duration_ms=dur, detail=f"HTTP {resp.status_code}")
        if resp.status_code != expected:
            return StepResult(ok=False, state="failed", duration_ms=dur, detail=f"Expected {expected}, got {resp.status_code}")
        return StepResult(ok=True, state="ok", duration_ms=dur)
    except httpx.TimeoutException as exc:
        dur = round((ctx.clock() - t0) * 1000.0, 2)
        return StepResult(ok=False, state="timeout", duration_ms=dur, detail=str(exc))
    except Exception as exc:
        dur = round((ctx.clock() - t0) * 1000.0, 2)
        return StepResult(ok=False, state="failed", duration_ms=dur, detail=str(exc))
