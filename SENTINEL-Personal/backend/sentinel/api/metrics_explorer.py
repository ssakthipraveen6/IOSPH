from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from sentinel.api.cache import cached_view
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.envscope import request_scope, scoped_range, series_filter
from sentinel.stores.metrics import MetricsClient, StoreUnavailable

router = APIRouter(prefix="/api/metrics", tags=["metrics-explorer"])


@router.get("/names")
@cached_view(60.0)
def metric_names(
    request: Request,
    prefix: str = "",
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    metrics: MetricsClient = request.app.state.metrics
    try:
        try:
            names = metrics.metric_names(extra_filters=series_filter(request_scope(request)))
        except TypeError:
            names = metrics.metric_names()
    except StoreUnavailable:
        return {"names": [], "degraded": True}
    if prefix:
        names = [n for n in names if n.startswith(prefix)]
    return {"names": names[:1000]}


@router.get("/query")
def query_metrics(
    request: Request,
    q: list[str] = Query(default=[]),
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    if len(q) > 4:
        raise HTTPException(status_code=400, detail="At most 4 queries are allowed")
    metrics: MetricsClient = request.app.state.metrics
    now = datetime.now(timezone.utc)
    end = datetime.fromisoformat(to_ts.replace("Z", "+00:00")) if to_ts else now
    start = datetime.fromisoformat(from_ts.replace("Z", "+00:00")) if from_ts else end - timedelta(hours=1)

    scope = request_scope(request)
    results = []
    for expr in q:
        try:
            # Only the series of the environment chosen with the PROD/STG toggle.
            series = scoped_range(metrics, expr, start, end, 60, scope)
            results.append(
                {
                    "query": expr,
                    "series": [
                        {"labels": s.labels, "points": [[int(t.timestamp()), v] for t, v in s.points]}
                        for s in series
                    ],
                }
            )
        except StoreUnavailable:
            results.append({"query": expr, "series": [], "degraded": True})
    return {"results": results}
