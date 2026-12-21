"""AI usage endpoint (GET /api/apps/{app_id}/ai-usage).

Reports honest ``null`` values with readiness reason ``"not configured"`` for
each metric until live pod metrics are available, and calculates
``estimated_cost`` only when both ``tokens`` and
``settings.ai_price_per_1k_tokens`` are set.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from sentinel.auth.roles import Role, SessionUser, require_role

router = APIRouter(prefix="/api/apps", tags=["ai-usage"])


def _metric(value: float | int | None = None, reason: str = "not configured") -> dict[str, Any]:
    if value is None:
        return {"value": None, "status": "unavailable", "reason": reason}
    return {"value": value, "status": "ok", "reason": None}


def compute_estimated_cost(
    tokens: float | int | None,
    price_per_1k_tokens: float | None,
) -> tuple[float | None, str | None]:
    """Return ``(estimated_cost, reason)`` without fabricating missing data."""
    if price_per_1k_tokens is None:
        return None, "price not set"
    if tokens is None:
        return None, "not configured"
    return round((float(tokens) / 1000.0) * float(price_per_1k_tokens), 6), None


@router.get("/{app_id}/ai-usage")
def get_app_ai_usage(
    app_id: str,
    request: Request,
    user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict[str, Any]:
    """Return AI usage metrics for an application without fabricating values."""
    inv = request.app.state.inventory_store.everything
    if app_id not in inv.apps:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")

    settings = request.app.state.settings
    price_per_1k = getattr(settings, "ai_price_per_1k_tokens", None)

    # No live pod AI usage metrics are wired yet; keep values honestly null.
    requests_count: int | None = None
    tokens: float | None = None
    latency_ms: float | None = None
    error_rate: float | None = None

    cost_value, cost_reason = compute_estimated_cost(tokens, price_per_1k)
    estimated_cost = _metric(cost_value, cost_reason or "not configured")

    return {
        "app_id": app_id,
        "ready": False,
        "reason": "not configured",
        "price_per_1k_tokens": price_per_1k,
        "metrics": {
            "requests": _metric(requests_count),
            "tokens": _metric(tokens),
            "latency_ms": _metric(latency_ms),
            "error_rate": _metric(error_rate),
            "estimated_cost": estimated_cost,
        },
        "requests": requests_count,
        "tokens": tokens,
        "latency_ms": latency_ms,
        "error_rate": error_rate,
        "estimated_cost": cost_value,
        "estimated_cost_reason": cost_reason,
    }
