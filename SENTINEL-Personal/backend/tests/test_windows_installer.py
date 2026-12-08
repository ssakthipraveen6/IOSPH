"""Static checks of the Windows installer (PowerShell is parse-checked in CI)."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).parents[2]
WIN = ROOT / "infra" / "pre-req" / "01-windows-services"


def _install() -> str:
    return (WIN / "install.ps1").read_text(encoding="utf-8")


def test_every_service_has_a_winsw_xml_that_runs_the_launcher():
    services = re.search(r'\$Services = @\(([^)]*)\)', _install()).group(1)
    names = re.findall(r'"([a-z-]+)"', services)
    assert names == ["victoriametrics", "otelcol-gateway", "sentinel-api", "sentinel-worker"]
    targets = {"victoriametrics": "victoriametrics", "otelcol-gateway": "gateway", "sentinel-api": "api", "sentinel-worker": "worker"}
    for n in names:
        root = ET.parse(WIN / f"{n}.xml").getroot()
        assert root.findtext("id") == n
        assert root.findtext("executable") == r"%SENTINEL_HOME%\venv\Scripts\python.exe"
        assert f" {targets[n]}" in root.findtext("arguments")
        assert "password" not in (root.findtext("arguments") or "").lower()


def test_bundle_provides_every_binary_the_installer_needs():
    bundle = (ROOT / "infra" / "deploy" / "build-bundle.ps1").read_text(encoding="utf-8")
    for exe in ("otelcol-contrib.exe", "victoria-metrics-prod.exe", "vmbackup-prod.exe", "WinSW-x64.exe"):
        assert f"bin\\{exe}" in _install()
        assert exe in bundle
    assert '$ServerBin = Join-Path $Stage "bin"' in bundle


def test_installer_never_stores_secrets():
    text = _install()
    assert "SetEnvironmentVariable" not in text
    assert not re.search(r"\[(string|securestring)\]\$\w*(Password|Token|Secret)", text, re.I)


def test_restart_command_matches_the_gateway_service_id():
    from sentinel.config import Settings

    assert "otelcol-gateway" in " ".join(Settings().gateway_restart_command)


def test_pinned_downloads_have_checksums():
    import json

    v = json.loads((ROOT / "infra" / "deploy" / "versions.json").read_text())
    names = [f"otelcol-contrib_{v['otelcol_contrib']}_windows_amd64.tar.gz",
             f"otelcol-contrib_{v['otelcol_contrib']}_linux_amd64.rpm", "WinSW-x64.exe",
             f"victoria-metrics-windows-amd64-{v['victoriametrics']}.zip",
             f"vmutils-windows-amd64-{v['victoriametrics']}.zip"]
    for n in names:
        assert re.fullmatch(r"[0-9a-f]{64}", v["sha256"].get(n, "")), n
