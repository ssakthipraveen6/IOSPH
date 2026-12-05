"""One command starts every part: sentinel-launch --env sentinel.env all (4 Dec 2026)."""
from pathlib import Path

import pytest

from sentinel.config import Settings
from sentinel.launch import pick_targets, run_all


class FakeProc:
    def __init__(self, pid, code_after=None):
        self.pid, self._code_after, self._polls, self.terminated = pid, code_after, 0, False

    def poll(self):
        self._polls += 1
        if self.terminated:
            return 0
        if self._code_after is not None and self._polls > self._code_after:
            return 3
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated = True


def test_all_skips_parts_whose_program_is_missing(tmp_path):
    vm = tmp_path / "vm.exe"
    vm.write_text("x")
    s = Settings(victoria_bin=str(vm), otelcol_bin=str(tmp_path / "missing.exe"))
    targets, skipped = pick_targets(s, None)
    assert targets == ["victoriametrics", "api", "worker"]
    assert skipped and "gateway" in skipped[0]
    assert pick_targets(s, "worker,api")[0] == ["api", "worker"]
    with pytest.raises(SystemExit):
        pick_targets(s, "api,web")


def test_run_all_starts_in_order_and_stops_everything_when_one_part_exits():
    started, procs = [], []

    def popen(cmd):
        started.append(cmd)
        p = FakeProc(len(started), code_after=2 if cmd[-1] == "worker" else None)
        procs.append(p)
        return p

    code = run_all(Path("sentinel.env"), ["api", "worker"], ["--port", "8000"], popen=popen, sleep=lambda _s: None)
    assert code == 3
    assert started[0][-3:] == ["api", "--port", "8000"] and started[1][-1] == "worker"
    assert all(p.terminated for p in procs[:1])
