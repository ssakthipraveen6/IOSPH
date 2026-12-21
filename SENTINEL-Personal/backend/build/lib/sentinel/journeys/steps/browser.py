"""Playwright browser journey step."""
from __future__ import annotations

from pathlib import Path

from sentinel.journeys.steps import StepContext, StepResult


def _default_playwright():
    from playwright.sync_api import sync_playwright

    return sync_playwright()


def run(step: dict, ctx: StepContext) -> StepResult:
    t0 = ctx.clock()
    url = step.get("url")
    if not url and not step.get("actions"):
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing browser url or actions")

    timeout_ms = int(float(step.get("timeout_seconds", ctx.timeout_s)) * 1000)
    factory = ctx.playwright_factory or _default_playwright

    try:
        with factory() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                if url:
                    page.goto(url, timeout=timeout_ms)
                for act in step.get("actions", []):
                    if "goto" in act:
                        page.goto(act["goto"], timeout=timeout_ms)
                    elif "fill_from_secret" in act:
                        cfg = act["fill_from_secret"]
                        if ctx.get_secret is None:
                            return StepResult(ok=False, state="not_configured", duration_ms=round((ctx.clock() - t0) * 1000.0, 2), detail="Missing secret provider")
                        val = ctx.get_secret(cfg["secret"])
                        page.fill(cfg["selector"], val)
                    elif "click" in act:
                        page.click(act["click"])
                    elif "expect_text" in act:
                        body = page.content()
                        if act["expect_text"] not in body:
                            png = page.screenshot()
                            _save_shot(ctx, png)
                            return StepResult(
                                ok=False,
                                state="failed",
                                duration_ms=round((ctx.clock() - t0) * 1000.0, 2),
                                detail=f"Expected text not found: {act['expect_text']}",
                                screenshot_png=png,
                            )
                return StepResult(ok=True, state="ok", duration_ms=round((ctx.clock() - t0) * 1000.0, 2))
            finally:
                browser.close()
    except Exception as exc:
        return StepResult(ok=False, state="failed", duration_ms=round((ctx.clock() - t0) * 1000.0, 2), detail=str(exc))


def _save_shot(ctx: StepContext, png: bytes) -> None:
    if ctx.screenshots_dir is None or not png:
        return
    out_dir = Path(ctx.screenshots_dir) / ctx.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{ctx.step_id}.png").write_bytes(png)
