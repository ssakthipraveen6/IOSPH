from datetime import datetime, timezone
from pathlib import Path

from sentinel.alerts.engine import Alert, AlertEngine, AlertRule
from sentinel.inventory.loader import InventoryStore


def _make_inv(tmp_path: Path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(exist_ok=True)
    (tmp_path / "teams.yaml").write_text(
        "teams:\n"
        "  - id: ci-team\n"
        "    emails:\n"
        "      - ci-team@example.internal\n"
        "      - dup@example.internal\n"
        "  - id: iam-team\n"
        "    emails:\n"
        "      - iam@example.internal\n",
        encoding="utf-8",
    )
    (tmp_path / "shared.yaml").write_text(
        "items:\n"
        "  - id: corp-sso\n"
        "    kind: sso\n"
        "    name: Corporate SSO\n"
        "    owner_group: iam-team\n"
        "    snow_ci: CI-SSO\n"
        "    hosts: [sso.example.internal]\n",
        encoding="utf-8",
    )
    (apps_dir / "jenkins.yaml").write_text(
        "schema: 2\n"
        "app: jenkins\n"
        "name: Jenkins\n"
        "owner_group: ci-team\n"
        "snow_ci: CI-JNK\n"
        "runbook: https://wiki.example.internal/jenkins\n"
        "components:\n"
        "  - id: controller\n"
        "    kind: server\n"
        "    name: Controller\n"
        "    owner_group: ci-team\n"
        "    hosts: [jnk-01]\n"
        "    runbook: https://wiki.example.internal/jenkins-ctl\n"
        "  - id: worker\n"
        "    kind: server\n"
        "    name: Worker\n"
        "    owner_group: ci-team\n"
        "    hosts: [jnk-02]\n",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert res.errors == []
    return res.inventory


def test_m1_routing_and_m2_runbook(tmp_path):
    from sentinel.alerts.engine import DetectedItem
    from sentinel.alerts.routing import recipients_for, resolve_runbook

    inv = _make_inv(tmp_path)
    now = datetime.now(timezone.utc)

    # M1.1 & M1.4: rule.notify + team emails, deduplicated
    from types import SimpleNamespace
    rule = SimpleNamespace(notify=["oncall@example.internal", "dup@example.internal"])
    al = Alert(id="a1", rule_id="r1", component_id="jenkins/controller", started_at=now, ended_at=None, severity="critical", last_value=95.0)
    rec = recipients_for(al, rule, inv)
    assert rec == ["oncall@example.internal", "dup@example.internal", "ci-team@example.internal"]

    # M1.2: shared item owner_group
    al_sso = Alert(id="a2", rule_id="r1", component_id="shared/corp-sso", started_at=now, ended_at=None, severity="warning", last_value=2.0)
    rec_sso = recipients_for(al_sso, SimpleNamespace(notify=[]), inv)
    assert "iam@example.internal" in rec_sso

    # M1.5 & M1.6: engine uses routed recipients on fire & resolve, skips during maintenance
    sent: list[tuple[str, list[str]]] = []
    eng = AlertEngine(rules=[], metrics=None, send_fn=lambda a, r: sent.append((a.id, list(r))), resolving_s=0)
    eng.inventory = inv
    eng.sync_detected(
        "probe",
        [DetectedItem(rule_id="r1", component_id="jenkins/controller", severity="critical", value=95.0, notify=rule.notify)],
        now,
    )
    assert len(sent) == 1
    assert sent[-1][1] == ["oncall@example.internal", "dup@example.internal", "ci-team@example.internal"]

    # M2.1: precedence rule > component > app
    assert resolve_runbook("https://wiki.example.internal/rule", "jenkins/controller", inv) == "https://wiki.example.internal/rule"
    assert resolve_runbook("", "jenkins/controller", inv) == "https://wiki.example.internal/jenkins-ctl"
    assert resolve_runbook("", "jenkins/worker", inv) == "https://wiki.example.internal/jenkins"
    assert resolve_runbook("", "shared/corp-sso", inv) is None


def test_m2_rejects_javascript_runbook_url(tmp_path):
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir(exist_ok=True)
    (apps_dir / "bad.yaml").write_text(
        "schema: 2\n"
        "app: bad\n"
        "name: Bad\n"
        "owner_group: ops\n"
        "snow_ci: CI-BAD\n"
        "runbook: javascript:alert(1)\n",
        encoding="utf-8",
    )
    store = InventoryStore(tmp_path)
    res = store.reload()
    assert len(res.errors) >= 1
    assert "bad.yaml" in res.errors[0].file
