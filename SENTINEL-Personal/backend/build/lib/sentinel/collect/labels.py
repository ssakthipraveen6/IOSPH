"""Shared telemetry identity labels, cardinality guard, and canonical health states."""
from __future__ import annotations

import re

SHARED_IDENTITY_LABELS: frozenset[str] = frozenset(
    {
        "service",
        "sentinel_app",
        "instance",
        "env",
        "region",
        "site",
        "component",
        "cluster",
        "namespace",
        "host",
        "collector_id",
    }
)

DENIED_LABEL_NAMES: frozenset[str] = frozenset(
    {
        "build_id",
        "commit_sha",
        "commit",
        "request_id",
        "trace_id",
        "span_id",
        "user_id",
        "username",
        "session_id",
        "job_url",
    }
)

_QUERY_STRING_RE = re.compile(r"https?://\S+\?\S+")

# Canonical seven health states plus disabled (Plan 19 Step 2).
HEALTH_STATES: tuple[str, ...] = (
    "healthy",
    "degraded",
    "critical",
    "unreachable",
    "stale",
    "unknown",
    "maintenance",
    "disabled",
)

HEALTH_SEVERITY_ORDER: dict[str, int] = {
    "critical": 0,
    "unreachable": 1,
    "stale": 2,
    "degraded": 3,
    "warning": 3,  # alias for degraded
    "unknown": 4,
    "no_data": 4,  # alias for unknown
    "maintenance": 5,
    "healthy": 6,
    "disabled": 7,
}


def normalize_health_state(raw: str | None) -> str:
    """Normalize legacy status aliases (`warning` -> `degraded`, `no_data` -> `unknown`)."""
    s = (raw or "").strip().lower()
    if s == "warning":
        return "degraded"
    if s in ("no_data", ""):
        return "unknown"
    return s if s in HEALTH_STATES else "unknown"


def health_severity_key(state: str | None) -> int:
    """Sort key ordering worst health states first."""
    return HEALTH_SEVERITY_ORDER.get(normalize_health_state(state), 4)


def filter_labels(labels: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Drop high-cardinality denied labels and values containing URL query strings.

    Returns ``(kept_labels, dropped_label_names)``.
    """
    kept: dict[str, str] = {}
    dropped: list[str] = []
    for k, v in labels.items():
        if k.lower() in DENIED_LABEL_NAMES or _QUERY_STRING_RE.search(str(v)):
            dropped.append(k)
        else:
            kept[k] = v
    return kept, dropped
