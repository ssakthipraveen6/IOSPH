"""Tests for sentinel-probe (stdlib-only host probe)."""
import json
from pathlib import Path
import sys

# Ensure probe/ is importable
PROBE_ROOT = Path(__file__).resolve().parents[1]
if str(PROBE_ROOT) not in sys.path:
    sys.path.insert(0, str(PROBE_ROOT))


def test_no_shell_true_in_probe():
    for py_file in (PROBE_ROOT / "sentinel_probe").rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "shell=True" not in text, f"Forbidden shell=True in {py_file}"


def test_nas_check_writes_and_cleans_up(tmp_path):
    from sentinel_probe.checks.nas import check_nas

    share = tmp_path / "share"
    share.mkdir()
    sample_file = share / "data.txt"
    sample_file.write_text("hello", encoding="utf-8")

    points = check_nas([str(share)], write_dir=str(share), host="srv-01")
    names = {p["name"] for p in points}
    assert "sentinel_probe_nas_ms" in names
    assert "sentinel_probe_nas_up" in names
    # Temp probe file must be cleaned up
    assert not (share / ".sentinel-probe-srv-01").exists()
    # No metric label may contain a path
    for p in points:
        for v in p.get("labels", {}).values():
            assert str(share) not in str(v)


def test_handles_and_tcp_from_fake_proc(tmp_path):
    from sentinel_probe.checks.handles import parse_file_nr
    from sentinel_probe.checks.tcp import parse_proc_net_tcp

    file_nr = tmp_path / "file-nr"
    file_nr.write_text("1280\t0\t1048576\n", encoding="utf-8")
    pts = parse_file_nr(file_nr)
    assert pts[0]["value"] == 1280.0
    assert pts[1]["value"] == 1048576.0

    proc_tcp = tmp_path / "tcp"
    proc_tcp.write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000\n"
        "   1: 0100007F:1F90 0100007F:C000 01 00000000:00000000\n",
        encoding="utf-8",
    )
    tcp_pts = parse_proc_net_tcp([proc_tcp])
    by_state = {p["labels"]["state"]: p["value"] for p in tcp_pts}
    assert by_state["LISTEN"] == 1.0
    assert by_state["ESTABLISHED"] == 1.0


def test_watch_files_detects_added_modified_removed(tmp_path):
    from sentinel_probe.checks.watch import scan_watched_files

    watched = tmp_path / "conf"
    watched.mkdir()
    f1 = watched / "app.conf"
    f1.write_text("port=8080\n", encoding="utf-8")
    state_file = tmp_path / "state.json"

    events1 = scan_watched_files([str(watched / "*.conf")], state_file)
    assert len(events1) == 1
    assert events1[0]["change"] == "added"

    f1.write_text("port=9090\n", encoding="utf-8")
    events2 = scan_watched_files([str(watched / "*.conf")], state_file)
    assert len(events2) == 1
    assert events2[0]["change"] == "modified"
    assert events2[0]["sha256_before"] != events2[0]["sha256_after"]

    f1.unlink()
    events3 = scan_watched_files([str(watched / "*.conf")], state_file)
    assert len(events3) == 1
    assert events3[0]["change"] == "removed"


def test_sbom_cyclonedx_validity():
    from sentinel_probe.checks.packages import build_cyclonedx_sbom

    sbom = build_cyclonedx_sbom("srv-01", [{"name": "openssl", "version": "3.0.13"}])
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert sbom["components"][0]["name"] == "openssl"
    assert json.dumps(sbom)


def test_sbom_upload_sends_ingest_token(monkeypatch):
    from sentinel_probe import __main__ as m
    from sentinel_probe.config import ProbeConfig

    sent = {}

    def fake_post(url, payload, headers=None, timeout=10.0):
        sent["url"], sent["headers"], sent["payload"] = url, headers, payload

    monkeypatch.setattr(m, "collect_packages", lambda: [{"name": "openssl", "version": "3.0.7"}])
    cfg = ProbeConfig(host="h1", app="jenkins", component="jenkins/c1", sbom_url="https://sentinel/api/ingest/sbom")
    assert m.upload_sbom(cfg, token_fn=lambda _c: "tok-123", post=fake_post) is True
    assert sent["headers"] == {"Authorization": "Bearer tok-123"}
    assert sent["payload"]["bomFormat"] == "CycloneDX"


def test_sbom_upload_skipped_without_token(monkeypatch):
    from sentinel_probe import __main__ as m
    from sentinel_probe.config import ProbeConfig
    from sentinel_probe.secrets import TokenUnavailable

    def no_token(_c):
        raise TokenUnavailable("none")

    called = []
    cfg = ProbeConfig(host="h1", app="a", component="a/c", sbom_url="https://s/api/ingest/sbom")
    assert m.upload_sbom(cfg, token_fn=no_token, post=lambda *a, **k: called.append(1)) is False
    assert called == []


def test_token_from_ccp_and_staging_env(monkeypatch):
    import io

    from sentinel_probe.config import ProbeConfig
    from sentinel_probe.secrets import TokenUnavailable, ingest_token

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = {}

    def opener(req, timeout, context):
        seen["url"] = req.full_url
        return Resp(b'{"Content": "from-ccp"}')

    cfg = ProbeConfig(host="h", app="a", component="a/c", ccp_url="https://ccp", ccp_app_id="SENT", ccp_safe="S1", ccp_object="TOK")
    assert ingest_token(cfg, opener=opener) == "from-ccp"
    assert "AppID=SENT" in seen["url"] and "Object=TOK" in seen["url"]

    monkeypatch.delenv("SENTINEL_INGEST_TOKEN", raising=False)
    plain = ProbeConfig(host="h", app="a", component="a/c")
    try:
        ingest_token(plain)
        raise AssertionError("expected TokenUnavailable")
    except TokenUnavailable:
        pass
    monkeypatch.setenv("SENTINEL_INGEST_TOKEN", "staging-tok")
    assert ingest_token(plain) == "staging-tok"


def test_ntp_has_no_internet_default(monkeypatch):
    import os as _os

    from sentinel_probe.checks import ntp

    calls = []
    monkeypatch.setattr(_os, "name", "nt")
    monkeypatch.setattr(ntp.subprocess, "run", lambda *a, **k: calls.append(a))
    assert ntp.check_ntp(None) == []
    assert calls == []
    from sentinel_probe.config import ProbeConfig

    assert ProbeConfig(host="h", app="a", component="a/c").ntp_server is None


def test_hung_check_times_out_and_is_not_restarted():
    import threading

    from sentinel_probe.__main__ import run_with_timeout

    release = threading.Event()
    starts = []

    def hung():
        starts.append(1)
        release.wait(5)
        return []

    first = run_with_timeout("nas-test", hung, 0.05)
    second = run_with_timeout("nas-test", hung, 0.05)
    release.set()
    assert first[0]["name"] == "sentinel_probe_check_timeout"
    assert second[0]["name"] == "sentinel_probe_check_timeout"
    assert len(starts) == 1


def test_launch_collector_passes_token_only_in_child_env(monkeypatch):
    import os as _os

    from sentinel_probe.__main__ import launch_collector
    from sentinel_probe.config import ProbeConfig

    monkeypatch.delenv("SENTINEL_INGEST_TOKEN", raising=False)
    seen = {}

    class P:
        def __init__(self, args, env):
            seen["args"], seen["env"] = args, env

        def wait(self):
            return 0

    rc = launch_collector(ProbeConfig(host="h", app="a", component="a/c"), "otelcol-contrib", "c.yaml", token_fn=lambda _c: "t0k", popen=P)
    assert rc == 0
    assert seen["env"]["SENTINEL_INGEST_TOKEN"] == "t0k"
    assert seen["args"] == ["otelcol-contrib", "--config=c.yaml"]
    assert "SENTINEL_INGEST_TOKEN" not in _os.environ


def test_metric_labels_never_carry_paths(tmp_path):
    from sentinel_probe.checks.nas import check_nas

    share = tmp_path / "share"
    share.mkdir()
    for p in check_nas([str(share)], write_dir=str(share), host="h"):
        for v in p.get("labels", {}).values():
            assert "/" not in str(v) and "\\\\" not in str(v), p


def test_probe_source_runs_on_python_3_9():
    """RHEL 9's system python3 is 3.9: no 3.10+ syntax in the probe."""
    import ast

    for py_file in (PROBE_ROOT / "sentinel_probe").rglob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        ast.parse(src, filename=str(py_file), feature_version=(3, 9))
        if "|" in src and ": " in src:
            assert "from __future__ import annotations" in src, f"{py_file}: add 'from __future__ import annotations' for X | None hints"


def test_os_release_and_sbom_os_properties():
    from sentinel_probe.checks.packages import build_cyclonedx_sbom, parse_os_release

    info = parse_os_release('NAME="Red Hat Enterprise Linux"\nID="rhel"\nVERSION_ID="9.4"\n# comment\n')
    assert info == {"name": "Red Hat Enterprise Linux", "id": "rhel", "version": "9.4", "build": ""}
    sbom = build_cyclonedx_sbom("srv-01", [], info)
    props = {p["name"]: p["value"] for p in sbom["metadata"]["component"]["properties"]}
    assert props == {"sentinel:os_name": "Red Hat Enterprise Linux", "sentinel:os_id": "rhel", "sentinel:os_version": "9.4"}
