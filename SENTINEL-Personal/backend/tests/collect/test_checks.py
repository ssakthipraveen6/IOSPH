from pathlib import Path
from sentinel.collect.checks import run_check
from sentinel.inventory.models import Component


def write(tmp_path: Path, code: str) -> Path:
    p = tmp_path / "chk.py"
    p.write_text(code, encoding="utf-8")
    return p


def fake_secret(name: str) -> str:
    return f"val-{name}"


def test_check_timeout_is_critical(tmp_path):
    comp = Component(id="chk", kind="custom_check", name="Chk", owner_group="dev", hosts=["t1"])
    r = run_check(comp, write(tmp_path, "import time; time.sleep(5)"), fake_secret, timeout_s=1)
    assert r.status == "critical"
    assert r.message == "check timed out"


def test_bad_json_is_critical(tmp_path):
    comp = Component(id="chk", kind="custom_check", name="Chk", owner_group="dev", hosts=["t1"])
    r = run_check(comp, write(tmp_path, "print('hello')"), fake_secret)
    assert r.status == "critical"
    assert r.message == "check output is not valid JSON"


def test_secret_passed_as_env_not_argument(tmp_path):
    comp = Component(
        id="chk",
        kind="custom_check",
        name="Chk",
        owner_group="dev",
        hosts=["t1"],
        secret="avi-ro",
    )
    code = (
        "import json, os, sys\n"
        "print(json.dumps({'status':'ok','message': os.environ.get('SENTINEL_CHECK_SECRET',''), 'metrics': {'args': len(sys.argv)}}))\n"
    )
    r = run_check(comp, write(tmp_path, code), fake_secret)
    assert r.status == "ok"
    assert r.message == "val-avi-ro"
    assert r.metrics["args"] == 1
