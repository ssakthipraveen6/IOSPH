import time
import httpx
import yaml

from sentinel.journeys.runner import run_journey


def test_failing_step_records_name_and_screenshot_and_skips_rest(tmp_path):
    p = tmp_path / "login.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "name": "login",
                "steps": [
                    {"name": "Open home", "type": "http", "url": "https://app.local/ok", "expect_status": 200},
                    {"name": "Check login", "type": "http", "url": "https://app.local/fail", "expect_status": 200},
                    {"name": "Never runs", "type": "http", "url": "https://app.local/ok", "expect_status": 200},
                ],
            }
        ),
        encoding="utf-8",
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/fail":
            return httpx.Response(500)
        return httpx.Response(200)

    res = run_journey(
        p,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        screenshot_fn=lambda: b"PNGDATA",
    )
    assert res.ok is False
    assert len(res.steps) == 3
    assert res.steps[1]["name"] == "Check login"
    assert res.steps[1]["ok"] is False
    assert res.steps[2]["state"] == "skipped"
    assert res.screenshot_png == b"PNGDATA"


def test_journey_timeout_fails_run(tmp_path):
    p = tmp_path / "slow.yaml"
    p.write_text(
        yaml.safe_dump({"name": "slow", "steps": [{"name": "Slow", "type": "http", "url": "https://app.local/slow"}]}),
        encoding="utf-8",
    )
    t = [0.0]

    def handler(req: httpx.Request) -> httpx.Response:
        t[0] += 130.0
        return httpx.Response(200)

    res = run_journey(p, http=httpx.Client(transport=httpx.MockTransport(handler)), clock=lambda: t[0], timeout_s=120.0)
    assert res.ok is False
    assert "timeout" in (res.steps[0]["error"] or "").lower()
