from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import time
import uuid

import httpx
import yaml

from sentinel.journeys.steps import StepContext, StepResult
from sentinel.journeys.steps.browser import run as run_browser
from sentinel.journeys.steps.git import run as run_git
from sentinel.journeys.steps.http import run as run_http
from sentinel.journeys.steps.jenkins import run as run_jenkins
from sentinel.journeys.steps.upload_download import run as run_upload_download

_STEP_RUNNERS = {
    "http": run_http,
    "git": run_git,
    "jenkins": run_jenkins,
    "upload_download": run_upload_download,
    "browser": run_browser,
}


@dataclass
class JourneyRun:
    ok: bool
    steps: list[dict]
    screenshot_png: bytes | None = None
    run_id: str = ""
    failed_step: int | None = None


def run_journey(
    spec: Path | dict,
    http: httpx.Client | None = None,
    screenshot_fn: Callable[[], bytes] | None = None,
    clock: Callable[[], float] | None = None,
    timeout_s: float = 120.0,
    get_secret: Callable[[str], str] | None = None,
    screenshots_dir: Path | None = None,
) -> JourneyRun:
    """Execute a synthetic journey (a YAML file or its parsed dict), marking remaining steps skipped on first failure."""
    if isinstance(spec, Path):
        spec = yaml.safe_load(spec.read_text(encoding="utf-8")) or {}
    steps_spec = spec.get("steps", [])
    from sentinel.net import make_client

    client = http or make_client(timeout=30.0)
    clk = clock or time.monotonic
    started = clk()
    run_id = str(uuid.uuid4())[:8]

    results: list[dict] = []
    failed_idx: int | None = None
    screenshot_png: bytes | None = None

    for idx, step in enumerate(steps_spec):
        name = step.get("name", f"step-{idx}")
        if failed_idx is not None:
            results.append({"name": name, "ms": 0.0, "ok": False, "state": "skipped", "error": "skipped after previous failure"})
            continue

        stype = step.get("type", "http")
        runner = _STEP_RUNNERS.get(stype)
        ctx = StepContext(
            http=client,
            get_secret=get_secret,
            clock=clk,
            timeout_s=float(step.get("timeout_seconds", timeout_s)),
            screenshots_dir=screenshots_dir,
            run_id=run_id,
            step_id=f"step-{idx}",
        )
        if runner is None:
            res = StepResult(ok=False, state="failed", duration_ms=0.0, detail=f"Unknown step type {stype}")
        else:
            res = runner(step, ctx)

        now = clk()
        if (now - started) > timeout_s:
            res = StepResult(ok=False, state="timeout", duration_ms=res.duration_ms, detail="Journey timeout exceeded")

        results.append(
            {
                "name": name,
                "ms": res.duration_ms,
                "ok": res.ok,
                "state": res.state,
                "error": res.detail,
                "attrs": res.attrs,
            }
        )
        if not res.ok:
            failed_idx = idx
            screenshot_png = res.screenshot_png or (screenshot_fn() if screenshot_fn else None)

    return JourneyRun(
        ok=failed_idx is None, steps=results, screenshot_png=screenshot_png, run_id=run_id, failed_step=failed_idx,
    )
