from datetime import datetime, timedelta, timezone

from sentinel.alerts.engine import AlertEngine, DetectedItem
from sentinel.maintenance import MaintenanceWindow


def test_sync_detected_fires_resolves_and_respects_maintenance():
    sent = []
    t0 = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    maint = [MaintenanceWindow(id="mw1", scope={"component": "jenkins/c2"}, start=t0 - timedelta(hours=1), end=t0 + timedelta(hours=1), reason="patch", created_by="ops")]

    eng = AlertEngine(
        rules=[],
        metrics=None,  # type: ignore[arg-type]
        windows_fn=lambda _now: maint,
        send_fn=lambda a, _r: sent.append(a),
        resolving_s=0,
    )

    eng.sync_detected(
        "anomaly",
        [
            DetectedItem(rule_id="anomaly/resource/host.cpu", component_id="jenkins/c1", severity="warning", value=6.2, message="spike"),
            DetectedItem(rule_id="anomaly/resource/host.cpu", component_id="jenkins/c2", severity="warning", value=5.5, message="spike in maint"),
        ],
        t0,
    )
    assert len(eng.firing_alerts()) == 2
    # Only c1 paged; c2 suppressed by maintenance window
    assert [a.component_id for a in sent] == ["jenkins/c1"]

    # Clear items -> resolves both
    eng.sync_detected("anomaly", [], t0 + timedelta(minutes=15))
    assert eng.firing_alerts() == []
