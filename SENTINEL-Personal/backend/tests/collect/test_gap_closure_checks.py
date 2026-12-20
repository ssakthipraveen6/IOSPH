from datetime import datetime, timezone
from pathlib import Path
import sys

_PROBE_DIR = Path(__file__).parents[3] / "probe"
if str(_PROBE_DIR) not in sys.path:
    sys.path.insert(0, str(_PROBE_DIR))

from sentinel.alerts.expiry_ladder import expiry_step_and_severity
from sentinel.inventory.models import AppFile, Credential, FixAction
from sentinel_probe.checks.cert_store import parse_certutil_store
from sentinel_probe.checks.services import parse_sc_query_state, parse_systemctl_active


def test_expiry_ladder_steps_and_override():
    assert expiry_step_and_severity(120) == (None, None, False)
    assert expiry_step_and_severity(90) == (90, "info", False)
    assert expiry_step_and_severity(60) == (60, "info", False)
    assert expiry_step_and_severity(25) == (30, "warning", False)
    assert expiry_step_and_severity(15) == (15, "critical", False)
    assert expiry_step_and_severity(7) == (7, "critical", False)
    assert expiry_step_and_severity(1) == (1, "critical", True)
    assert expiry_step_and_severity(0) == (0, "critical", True)
    assert expiry_step_and_severity(None) == (None, None, False)
    # Per-item override
    assert expiry_step_and_severity(40, ladder=[45, 10]) == (45, "info", False)


def test_probe_services_parsers():
    win_out = """
SERVICE_NAME: SentinelAgent
        TYPE               : 10  WIN32_OWN_PROCESS
        STATE              : 4  RUNNING
"""
    assert parse_sc_query_state(win_out) == "running"
    assert parse_sc_query_state("STATE : 1 STOPPED") == "stopped"
    assert parse_systemctl_active("active\n") == "running"
    assert parse_systemctl_active("inactive\n") == "stopped"
    assert parse_systemctl_active("unknown\n") == "unknown"


def test_probe_certutil_store_parser():
    sample = """
================ Certificate 0 ================
Serial Number: 1234
Issuer: CN=Corp CA
 NotBefore: 01/01/2025 00:00
 NotAfter: 25/12/2026 12:00
Subject: CN=jenkins.corp.local
Cert Hash(sha1): aa bb cc dd 11 22
"""
    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    certs = parse_certutil_store(sample, now=now)
    assert len(certs) == 1
    assert certs[0]["subject"] == "CN=jenkins.corp.local"
    assert certs[0]["thumbprint"] == "aabbccdd1122"
    assert certs[0]["days_left"] == 6


def test_k8s_readonly_clusterrole_exists_and_read_only():
    path = Path(__file__).parents[3] / "infra" / "pre-req" / "02-agent-and-probe" / "k8s" / "sentinel-readonly-clusterrole.yaml"
    text = path.read_text(encoding="utf-8")
    assert "kind: ClusterRole" in text
    assert "verbs: [\"get\", \"list\", \"watch\"]" in text
    assert "delete" not in text and "create" not in text and "patch" not in text


def test_gap_closure_model_fields():
    act = FixAction(
        id="restart-ctl",
        title="Restart controller",
        type="jenkins",
        target="ctl-1",
        verify={"expr": "jenkins_controller_up == 1", "within_minutes": 10},
        rollback="rollback-ctl",
    )
    assert act.verify is not None and act.rollback == "rollback-ctl"
    cred = Credential(id="c1", kind="certificate", expiry_ladder_days=[30, 7, 1])
    assert cred.expiry_ladder_days == [30, 7, 1]
    app = AppFile(app="mcp-server", name="MCP Server", owner_group="ai", snow_ci="CI-MCP", k8s_namespaces=["ai-tools"], profile="ai_service")
    assert app.profile == "ai_service" and app.k8s_namespaces == ["ai-tools"]
