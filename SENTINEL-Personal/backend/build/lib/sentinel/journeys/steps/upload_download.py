"""Artifact repository upload/download/SHA-256/delete journey step."""
from __future__ import annotations

import hashlib
import os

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
    timeout = float(step.get("timeout_seconds", ctx.timeout_s))
    size_bytes = int(step.get("size_bytes", 1048576))
    payload = os.urandom(size_bytes)
    expected_sha = hashlib.sha256(payload).hexdigest()

    try:
        t_up = ctx.clock()
        up_resp = ctx.http.put(url, content=payload, headers=headers, auth=auth, timeout=timeout)
        upload_ms = round((ctx.clock() - t_up) * 1000.0, 2)
        if up_resp.status_code in (401, 403):
            return StepResult(ok=False, state="auth_failed", duration_ms=round((ctx.clock() - t0) * 1000.0, 2), detail=f"HTTP {up_resp.status_code}")
        up_resp.raise_for_status()

        t_dl = ctx.clock()
        dl_resp = ctx.http.get(url, headers=headers, auth=auth, timeout=timeout)
        download_ms = round((ctx.clock() - t_dl) * 1000.0, 2)
        dl_resp.raise_for_status()
        actual_sha = hashlib.sha256(dl_resp.content).hexdigest()

        t_del = ctx.clock()
        del_resp = ctx.http.delete(url, headers=headers, auth=auth, timeout=timeout)
        delete_ms = round((ctx.clock() - t_del) * 1000.0, 2)
        del_resp.raise_for_status()

        dur = round((ctx.clock() - t0) * 1000.0, 2)
        if actual_sha != expected_sha:
            return StepResult(ok=False, state="failed", duration_ms=dur, detail="SHA-256 mismatch after download")
        return StepResult(
            ok=True,
            state="ok",
            duration_ms=dur,
            attrs={"upload_ms": upload_ms, "download_ms": download_ms, "delete_ms": delete_ms},
        )
    except httpx.TimeoutException as exc:
        return StepResult(ok=False, state="timeout", duration_ms=round((ctx.clock() - t0) * 1000.0, 2), detail=str(exc))
    except Exception as exc:
        return StepResult(ok=False, state="failed", duration_ms=round((ctx.clock() - t0) * 1000.0, 2), detail=str(exc))
