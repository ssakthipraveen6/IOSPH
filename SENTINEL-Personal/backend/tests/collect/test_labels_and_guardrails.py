import time

import pytest

from sentinel.api.guardrails import (
    TokenBucket,
    compute_audit_hash,
    validate_query_window,
    verify_audit_chain,
    verify_webhook_hmac,
)
from sentinel.collect.labels import (
    SHARED_IDENTITY_LABELS,
    filter_labels,
    health_severity_key,
    normalize_health_state,
)
from sentinel.collect.pollers.breaker import retry_delay_with_jitter
from sentinel.collect.pollers.registry import BudgetRegistry


def test_shared_labels_and_cardinality_guard():
    assert {"service", "sentinel_app", "instance", "env", "region", "collector_id"} <= SHARED_IDENTITY_LABELS
    kept, dropped = filter_labels(
        {
            "sentinel_app": "jenkins",
            "region": "emea",
            "build_id": "12345",
            "commit_sha": "deadbeef",
            "endpoint": "https://jenkins.corp.local/api?token=abc",
        }
    )
    assert kept == {"sentinel_app": "jenkins", "region": "emea"}
    assert set(dropped) == {"build_id", "commit_sha", "endpoint"}


def test_seven_health_states_aliases_and_sort():
    assert normalize_health_state("warning") == "degraded"
    assert normalize_health_state("no_data") == "unknown"
    assert normalize_health_state("stale") == "stale"
    assert normalize_health_state("unreachable") == "unreachable"
    states = ["healthy", "maintenance", "unknown", "degraded", "stale", "unreachable", "critical"]
    assert sorted(states, key=health_severity_key) == [
        "critical",
        "unreachable",
        "stale",
        "degraded",
        "unknown",
        "maintenance",
        "healthy",
    ]


def test_budget_semaphore_and_backoff_jitter():
    budgets = BudgetRegistry(default_limit=2)
    b = budgets.get("pack.jenkins")
    assert b.acquire(blocking=False)
    assert b.acquire(blocking=False)
    assert not b.acquire(blocking=False)
    b.release()
    assert b.acquire(blocking=False)
    b.release()
    b.release()

    for attempt in range(5):
        delay = retry_delay_with_jitter(attempt, base_s=10.0, max_s=60.0, jitter_pct=0.2)
        expected_cap = min(10.0 * (2 ** attempt), 60.0)
        assert expected_cap * 0.8 <= delay <= expected_cap * 1.2


def test_api_guardrails_window_and_token_bucket():
    # Valid window
    validate_query_window(0.0, 3600.0, step_s=60.0, max_range_days=90, max_points=11000)

    # Range too wide (> 90 days)
    with pytest.raises(ValueError, match="range"):
        validate_query_window(0.0, 100 * 86400.0, step_s=3600.0, max_range_days=90, max_points=11000)

    # Too many points (> 11,000)
    with pytest.raises(ValueError, match="points"):
        validate_query_window(0.0, 20000.0, step_s=1.0, max_range_days=90, max_points=11000)

    bucket = TokenBucket(rate_per_s=10.0, capacity=2.0)
    assert bucket.allow(now=100.0)
    assert bucket.allow(now=100.0)
    assert not bucket.allow(now=100.0)
    assert bucket.allow(now=100.2)


def test_audit_hash_chain_and_webhook_hmac():
    r1 = {
        "actor": "alice",
        "action": "rule.update",
        "target": "r1",
        "detail_json": '{"before":1,"after":2}',
        "at": "2026-12-19T10:00:00Z",
        "prev_hash": "",
    }
    r1["row_hash"] = compute_audit_hash(r1["prev_hash"], r1["actor"], r1["action"], r1["target"], r1["detail_json"], r1["at"])
    r2 = {
        "actor": "bob",
        "action": "maint.create",
        "target": "m1",
        "detail_json": "{}",
        "at": "2026-12-19T10:05:00Z",
        "prev_hash": r1["row_hash"],
    }
    r2["row_hash"] = compute_audit_hash(r2["prev_hash"], r2["actor"], r2["action"], r2["target"], r2["detail_json"], r2["at"])

    assert verify_audit_chain([r1, r2]) is True
    tampered = dict(r2, action="maint.delete")
    assert verify_audit_chain([r1, tampered]) is False

    import hashlib, hmac
    body = b'{"event":"deploy","app":"jenkins"}'
    secret = "wh-secret"
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert verify_webhook_hmac(body, sig, secret, ts, now=ts)
    assert not verify_webhook_hmac(body, "bad-sig", secret, ts, now=ts)
    assert not verify_webhook_hmac(body, sig, secret, ts - 600, now=ts)
