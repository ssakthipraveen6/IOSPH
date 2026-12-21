"""Git journey step (ls-remote and optional push/reset via GIT_ASKPASS)."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile

from sentinel.journeys.steps import StepContext, StepResult


def run(step: dict, ctx: StepContext) -> StepResult:
    t0 = ctx.clock()
    repo = step.get("repo")
    if not repo:
        return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail="Missing repo URL")

    secret_name = step.get("secret")
    cred_val = ""
    if secret_name:
        if ctx.get_secret is None:
            return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail=f"Missing secret {secret_name}")
        try:
            cred_val = ctx.get_secret(secret_name)
        except Exception:
            return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail=f"Missing secret {secret_name}")
        if not cred_val:
            return StepResult(ok=False, state="not_configured", duration_ms=0.0, detail=f"Empty secret {secret_name}")

    timeout = float(step.get("timeout_seconds", ctx.timeout_s))
    git_bin = str(step.get("git_bin", "git"))
    user, pw = cred_val.split(":", 1) if ":" in cred_val else ("x-token-auth", cred_val)

    with tempfile.TemporaryDirectory() as tmpdir:
        askpass = Path(tmpdir) / ("askpass.bat" if os.name == "nt" else "askpass.sh")
        if os.name == "nt":
            askpass.write_text("@echo off\r\nif \"%1\"==\"Username\" (echo %SENTINEL_GIT_USER%) else (echo %SENTINEL_GIT_PASS%)\r\n", encoding="utf-8")
        else:
            askpass.write_text("#!/bin/sh\ncase \"$1\" in *Username*) echo \"$SENTINEL_GIT_USER\";; *) echo \"$SENTINEL_GIT_PASS\";; esac\n", encoding="utf-8")
            os.chmod(askpass, 0o700)

        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        if cred_val:
            env["GIT_ASKPASS"] = str(askpass)
            env["SENTINEL_GIT_USER"] = user
            env["SENTINEL_GIT_PASS"] = pw

        try:
            t_ls = ctx.clock()
            proc = ctx.subprocess_run([git_bin, "ls-remote", "--heads", repo], env=env, timeout=timeout, capture_output=True, text=True)
            ls_ms = round((ctx.clock() - t_ls) * 1000.0, 2)
            dur = round((ctx.clock() - t0) * 1000.0, 2)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "").strip()
                state = "auth_failed" if "Authentication failed" in err or "401" in err or "403" in err else "failed"
                return StepResult(ok=False, state=state, duration_ms=dur, detail=err or f"git exited {proc.returncode}")
            return StepResult(ok=True, state="ok", duration_ms=dur, attrs={"ls_remote_ms": ls_ms})
        except subprocess.TimeoutExpired as exc:
            dur = round((ctx.clock() - t0) * 1000.0, 2)
            return StepResult(ok=False, state="timeout", duration_ms=dur, detail=str(exc))
        except Exception as exc:
            dur = round((ctx.clock() - t0) * 1000.0, 2)
            return StepResult(ok=False, state="failed", duration_ms=dur, detail=str(exc))
