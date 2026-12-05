"""Tests for Plan 9 Task 1: Real journey steps (http, git, jenkins, upload_download, browser)."""
import hashlib
from pathlib import Path
import subprocess

import httpx
import yaml

from sentinel.journeys.runner import run_journey
from sentinel.journeys.steps import StepContext


def _spy_ctx(http=None, get_secret=None, subprocess_run=None, playwright_factory=None, tmp_path=None):
    return StepContext(
        http=http,
        get_secret=get_secret,
        screenshots_dir=tmp_path / "shots" if tmp_path else None,
        run_id="run-1",
        step_id="step-1",
        subprocess_run=subprocess_run,
        playwright_factory=playwright_factory,
    )


def test_unknown_step_type_fails(tmp_path):
    p = tmp_path / "unknown.yaml"
    p.write_text(yaml.safe_dump({"name": "u", "steps": [{"name": "Bad", "type": "magic"}]}), encoding="utf-8")
    res = run_journey(p)
    assert res.ok is False
    assert res.steps[0]["state"] == "failed"


def test_missing_credential_returns_not_configured(tmp_path):
    p = tmp_path / "missing_sec.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "name": "sec",
                "steps": [
                    {"name": "Git", "type": "git", "repo": "https://git.local/repo.git", "secret": "missing-key"},
                ],
            }
        ),
        encoding="utf-8",
    )
    res = run_journey(p, get_secret=lambda _k: (_ for _ in ()).throw(KeyError("missing")))
    assert res.ok is False
    assert res.steps[0]["state"] == "not_configured"


def test_git_step_runs_subprocess_ls_remote(tmp_path):
    calls = []

    def fake_run(cmd, env=None, timeout=None, capture_output=True, text=True):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="deadbeef\tHEAD\n", stderr="")

    from sentinel.journeys.steps.git import run as run_git

    ctx = _spy_ctx(get_secret=lambda _k: "user:pass", subprocess_run=fake_run, tmp_path=tmp_path)
    res = run_git({"name": "Git", "repo": "https://git.local/canary.git", "secret": "git-tok"}, ctx)
    assert res.ok is True
    assert res.state == "ok"
    assert len(calls) == 1
    assert "ls-remote" in calls[0]
    assert "ls_remote_ms" in res.attrs


def test_jenkins_step_triggers_and_follows_queue(tmp_path):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path == "/job/canary/build":
            return httpx.Response(201, headers={"Location": "https://jnk.local/queue/item/42/"})
        if req.url.path == "/queue/item/42/api/json":
            return httpx.Response(200, json={"executable": {"url": "https://jnk.local/job/canary/7/"}})
        if req.url.path == "/job/canary/7/api/json":
            return httpx.Response(200, json={"result": "SUCCESS", "duration": 1200, "timestamp": 1000, "builtOn": "win-01"})
        return httpx.Response(404)

    from sentinel.journeys.steps.jenkins import run as run_jenkins

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ctx = _spy_ctx(http=http, get_secret=lambda _k: "u:p", tmp_path=tmp_path)
    res = run_jenkins({"name": "JNK", "url": "https://jnk.local", "job": "canary", "secret": "jnk-tok"}, ctx)
    assert res.ok is True
    assert res.attrs["result"] == "SUCCESS"
    assert res.attrs["built_on"] == "win-01"
    assert ("POST", "/job/canary/build") in calls


def test_upload_download_step_verifies_sha256_and_deletes(tmp_path):
    stored: dict[str, bytes] = {}
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.method)
        if req.method == "PUT":
            stored["blob"] = req.content
            return httpx.Response(201)
        if req.method == "GET":
            return httpx.Response(200, content=stored["blob"])
        if req.method == "DELETE":
            stored.pop("blob", None)
            return httpx.Response(204)
        return httpx.Response(405)

    from sentinel.journeys.steps.upload_download import run as run_updown

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ctx = _spy_ctx(http=http, get_secret=lambda _k: "tok", tmp_path=tmp_path)
    res = run_updown({"name": "Art", "url": "https://art.local/repo/canary.bin", "secret": "art-tok", "size_bytes": 4096}, ctx)
    assert res.ok is True
    assert calls == ["PUT", "GET", "DELETE"]
    assert "blob" not in stored
    assert "upload_ms" in res.attrs and "download_ms" in res.attrs


def test_browser_step_runs_actions_and_saves_screenshot_on_failure(tmp_path):
    actions = []

    class _FakePage:
        def goto(self, url, timeout=None):
            actions.append(("goto", url))

        def fill(self, sel, val):
            actions.append(("fill", sel))

        def click(self, sel):
            actions.append(("click", sel))

        def content(self):
            return "<html><body>Error 500</body></html>"

        def screenshot(self):
            return b"FAKEPNG"

    class _FakeBrowser:
        def new_page(self):
            return _FakePage()

        def close(self):
            pass

    class _FakePlaywright:
        chromium = type("C", (), {"launch": lambda self, headless=True: _FakeBrowser()})()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    from sentinel.journeys.steps.browser import run as run_browser

    ctx = _spy_ctx(get_secret=lambda _k: "pw", playwright_factory=lambda: _FakePlaywright(), tmp_path=tmp_path)
    res = run_browser(
        {
            "name": "UI",
            "url": "https://app.local",
            "actions": [
                {"goto": "https://app.local/login"},
                {"fill_from_secret": {"selector": "#pw", "secret": "app-pw"}},
                {"click": "#submit"},
                {"expect_text": "Welcome"},
            ],
        },
        ctx,
    )
    assert res.ok is False
    assert res.state == "failed"
    assert res.screenshot_png == b"FAKEPNG"
    assert (tmp_path / "shots" / "run-1" / "step-1.png").read_bytes() == b"FAKEPNG"
    assert ("goto", "https://app.local/login") in actions
    assert ("fill", "#pw") in actions


class _FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_jenkins_step_waits_for_quiet_period_and_running_build(tmp_path):
    """Real Jenkins: the queue item has no build for a few polls, then the build runs, then finishes."""
    state = {"queue_polls": 0, "build_polls": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/job/canary/build":
            return httpx.Response(201, headers={"Location": "https://jnk.local/queue/item/42/"})
        if req.url.path == "/queue/item/42/api/json":
            state["queue_polls"] += 1
            if state["queue_polls"] < 3:
                return httpx.Response(200, json={"inQueueSince": 1000, "why": "In the quiet period"})
            return httpx.Response(200, json={"inQueueSince": 1000, "executable": {"url": "https://jnk.local/job/canary/7/"}})
        if req.url.path == "/job/canary/7/api/json":
            state["build_polls"] += 1
            if state["build_polls"] < 3:
                return httpx.Response(200, json={"building": True, "result": None, "timestamp": 6000, "builtOn": "win-01"})
            return httpx.Response(200, json={"building": False, "result": "SUCCESS", "duration": 1200, "timestamp": 6000, "builtOn": "win-01"})
        return httpx.Response(404)

    from sentinel.journeys.steps.jenkins import run as run_jenkins

    clock = _FakeClock()
    ctx = _spy_ctx(http=httpx.Client(transport=httpx.MockTransport(handler)), get_secret=lambda _k: "u:p", tmp_path=tmp_path)
    ctx.clock = clock
    ctx.sleep = clock.sleep
    res = run_jenkins({"url": "https://jnk.local", "job": "canary", "secret": "s", "timeout_seconds": 60, "max_queue_wait_ms": 60000}, ctx)
    assert res.ok is True, res.detail
    assert res.attrs["queue_wait_ms"] == 5000.0
    assert state["queue_polls"] == 3 and state["build_polls"] == 3


def test_jenkins_step_times_out_when_build_never_starts(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/job/canary/build":
            return httpx.Response(201, headers={"Location": "https://jnk.local/queue/item/9/"})
        return httpx.Response(200, json={"inQueueSince": 1, "why": "Waiting for next available executor"})

    from sentinel.journeys.steps.jenkins import run as run_jenkins

    clock = _FakeClock()
    ctx = _spy_ctx(http=httpx.Client(transport=httpx.MockTransport(handler)), get_secret=lambda _k: "u:p", tmp_path=tmp_path)
    ctx.clock = clock
    ctx.sleep = clock.sleep
    res = run_jenkins({"url": "https://jnk.local", "job": "canary", "secret": "s", "timeout_seconds": 20}, ctx)
    assert res.ok is False and res.state == "timeout"
    assert "Waiting for next available executor" in res.detail
