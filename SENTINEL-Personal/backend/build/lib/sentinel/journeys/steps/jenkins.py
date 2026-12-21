"""Jenkins build journey step.

Triggers the canary job, waits for its queue item to get a build (Jenkins holds
new items for the quiet period, usually 5 s), then waits for the build to finish.
Both waits are polled and bounded by the step's time limit.
"""
from __future__ import annotations

import httpx

from sentinel.journeys.steps import StepContext, StepResult


def _ms(ctx: StepContext, t0: float) -> float:
    return round((ctx.clock() - t0) * 1000.0, 2)


def run(step: dict, ctx: StepContext) -> StepResult:
    t0 = ctx.clock()
    base = str(step.get("url", "")).rstrip("/")
    job = step.get("job")
    if not base or not job or ctx.http is None:
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing url, job, or http client")

    auth_res = ctx.auth_from_secret(step.get("secret"))
    if auth_res is None:
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing credential")
    headers, auth = auth_res
    timeout = float(step.get("timeout_seconds", ctx.timeout_s))
    poll_s = float(step.get("poll_interval_seconds", 2.0))
    wait_for_completion = bool(step.get("wait_for_completion", True))
    deadline = t0 + timeout

    def remaining() -> float:
        return deadline - ctx.clock()

    def get_json(url: str) -> dict:
        resp = ctx.http.get(url, headers=headers, auth=auth, timeout=max(1.0, min(30.0, remaining())))
        if resp.status_code in (401, 403):
            raise PermissionError(f"HTTP {resp.status_code}")
        resp.raise_for_status()
        return resp.json()

    try:
        trig = ctx.http.post(f"{base}/job/{job}/build", headers=headers, auth=auth, timeout=max(1.0, min(30.0, timeout)))
        if trig.status_code in (401, 403):
            return StepResult(ok=False, state="auth_failed", duration_ms=_ms(ctx, t0), detail=f"HTTP {trig.status_code}")
        trig.raise_for_status()
        queue_url = trig.headers.get("Location", "").rstrip("/")
        if not queue_url:
            return StepResult(ok=False, state="failed", duration_ms=_ms(ctx, t0), detail="Missing queue Location header")

        # 1. Wait for the queue item to leave the queue.
        q_data: dict = {}
        exe = ""
        while True:
            q_data = get_json(f"{queue_url}/api/json")
            if q_data.get("cancelled"):
                return StepResult(ok=False, state="failed", duration_ms=_ms(ctx, t0), detail="Queue item was cancelled")
            exe = ((q_data.get("executable") or {}).get("url") or "").rstrip("/")
            if exe:
                break
            if remaining() <= 0:
                why = q_data.get("why") or "still queued"
                return StepResult(ok=False, state="timeout", duration_ms=_ms(ctx, t0), detail=f"Build did not start within {timeout:.0f}s: {why}")
            ctx.sleep(min(poll_s, max(0.0, remaining())))

        # 2. Read the build, and wait for it to finish when asked.
        while True:
            b_data = get_json(f"{exe}/api/json")
            if not wait_for_completion or not b_data.get("building", False) and b_data.get("result") is not None:
                break
            if remaining() <= 0:
                return StepResult(
                    ok=False,
                    state="timeout",
                    duration_ms=_ms(ctx, t0),
                    detail=f"Build still running after {timeout:.0f}s",
                    attrs={"built_on": str(b_data.get("builtOn", ""))},
                )
            ctx.sleep(min(poll_s, max(0.0, remaining())))

        in_queue_since = q_data.get("inQueueSince")
        build_ts = b_data.get("timestamp")
        queue_wait_ms = float(build_ts - in_queue_since) if (in_queue_since and build_ts and build_ts >= in_queue_since) else None
        build_ms = float(b_data["duration"]) if b_data.get("duration") else None
        result = b_data.get("result")
        built_on = str(b_data.get("builtOn", ""))
        attrs = {"queue_wait_ms": queue_wait_ms, "build_ms": build_ms, "built_on": built_on, "result": result}
        dur = _ms(ctx, t0)

        max_wait = step.get("max_queue_wait_ms")
        if max_wait is not None and queue_wait_ms is not None and queue_wait_ms > float(max_wait):
            return StepResult(ok=False, state="failed", duration_ms=dur, detail=f"queue_wait_ms {queue_wait_ms:.0f} > {max_wait}", attrs=attrs)

        if not wait_for_completion:
            return StepResult(ok=True, state="ok", duration_ms=dur, attrs=attrs)
        expect = str(step.get("expect_result", "SUCCESS"))
        ok = result == expect
        return StepResult(ok=ok, state="ok" if ok else "failed", duration_ms=dur, detail=None if ok else f"Build result: {result}", attrs=attrs)
    except PermissionError as exc:
        return StepResult(ok=False, state="auth_failed", duration_ms=_ms(ctx, t0), detail=str(exc))
    except httpx.TimeoutException as exc:
        return StepResult(ok=False, state="timeout", duration_ms=_ms(ctx, t0), detail=str(exc))
    except Exception as exc:
        return StepResult(ok=False, state="failed", duration_ms=_ms(ctx, t0), detail=str(exc))
