"""GET /api/readiness: is each data source flowing, and if not, why not.

Every view's empty tiles read this, so it is not closed by the view gate.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.envscope import current_env
from sentinel.readiness import Evidence, evaluate, gather_evidence, summary, to_dicts, views_map
from sentinel.switches import switches_for_request

router = APIRouter(prefix="/api/readiness", tags=["readiness"])


def _fetch_secret(name: str) -> str:
    from sentinel.secrets import get_secret

    return get_secret(name)


@router.get("")
@cached_view(30.0)
def get_readiness(request: Request, _user: SessionUser = Depends(require_role(Role.viewer))) -> dict:
    settings = request.app.state.settings
    inv = request.app.state.inventory_store.current
    demo = current_env.get() == "stg_demo"
    now = datetime.now(timezone.utc)
    evidence = None if demo else gather_evidence(
        request.app.state.metrics,
        getattr(request.app.state, "session_factory", None),
        getattr(request.app.state, "log_store", None),
        now,
    )
    states = evaluate(
        settings, inv, evidence or Evidence(), switches=switches_for_request(request),
        fetch_secret=_fetch_secret, now=now, demo=demo,
    )
    signals: list[dict] = []
    if not demo:
        from sentinel import signal_coverage

        present: set[str] | None
        try:
            present = set(request.app.state.metrics.metric_names())
        except Exception:  # noqa: BLE001 - store down: signals show "metrics store down"
            present = None
        signals = signal_coverage.coverage(inv, present, switches=switches_for_request(request))
    return {
        "generated_at": now.isoformat(),
        "signals": signals,
        "demo": demo,
        "store_down": bool(evidence and evidence.store_down),
        "sources": to_dicts(states),
        "summary": summary(states),
        "views_map": views_map(),
    }
