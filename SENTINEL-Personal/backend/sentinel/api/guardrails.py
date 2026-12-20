"""API guardrails: query window checks, token-bucket rate limit, audit hash chain, and webhook HMAC."""
from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections.abc import Iterable
from typing import Any


def validate_query_window(
    start_ts: float,
    end_ts: float,
    *,
    step_s: float = 60.0,
    max_range_days: int = 90,
    max_points: int = 11_000,
) -> None:
    """Raise ``ValueError`` if a metric/log query range or point count exceeds guardrails."""
    span = end_ts - start_ts
    if span < 0:
        raise ValueError("query range invalid: end precedes start")
    max_span = max_range_days * 86400.0
    if span > max_span:
        raise ValueError(f"query range exceeds maximum of {max_range_days} days")
    if step_s <= 0:
        raise ValueError("query step must be positive")
    points = span / step_s
    if points > max_points:
        raise ValueError(f"query produces {int(points)} points (max {max_points})")


class TokenBucket:
    """Thread-safe in-process token bucket (per-user, per-endpoint group)."""

    def __init__(self, rate_per_s: float, capacity: float | None = None) -> None:
        self._rate = max(0.01, float(rate_per_s))
        self._capacity = max(1.0, float(capacity if capacity is not None else rate_per_s))
        self._tokens = self._capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def allow(self, cost: float = 1.0, *, now: float | None = None) -> bool:
        t = self._last if now is None and False else (time.monotonic() if now is None else now)
        with self._lock:
            elapsed = max(0.0, t - self._last)
            self._last = t
            self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
            if self._tokens >= cost:
                self._tokens -= cost
                return True
            return False


def compute_audit_hash(
    prev_hash: str,
    actor: str,
    action: str,
    target: str,
    detail_json: str,
    at_iso: str,
) -> str:
    """Compute SHA-256 chain hash for an audit log row."""
    payload = "|".join([prev_hash or "", actor, action, target, detail_json, at_iso])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def verify_audit_chain(rows: Iterable[dict[str, Any]]) -> bool:
    """Verify sequential tamper-evidence of audit rows carrying ``prev_hash`` and ``row_hash``."""
    prev = ""
    for row in rows:
        row_prev = str(row.get("prev_hash") or "")
        if row_prev != prev:
            return False
        expected = compute_audit_hash(
            row_prev,
            str(row.get("actor") or ""),
            str(row.get("action") or ""),
            str(row.get("target") or ""),
            str(row.get("detail_json") or ""),
            str(row.get("at") or ""),
        )
        if not hmac.compare_digest(expected, str(row.get("row_hash") or "")):
            return False
        prev = expected
    return True


def verify_webhook_hmac(
    body: bytes,
    signature: str,
    secret: str,
    timestamp: int,
    *,
    max_skew_s: int = 300,
    now: int | None = None,
) -> bool:
    """Verify HMAC-SHA256 webhook signature (``ts.body``) with replay window check."""
    if not secret or not signature:
        return False
    ref = int(time.time()) if now is None else int(now)
    if abs(ref - int(timestamp)) > max_skew_s:
        return False
    signed = f"{int(timestamp)}.".encode("utf-8") + body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    clean_sig = signature.strip().removeprefix("sha256=")
    return hmac.compare_digest(expected, clean_sig)
