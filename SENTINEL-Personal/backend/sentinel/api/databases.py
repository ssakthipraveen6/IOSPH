from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from sentinel.api.cache import cached_view
from sentinel.api.topology import request_states
from sentinel.auth.roles import Role, SessionUser, require_role
from sentinel.inventory.loader import InventoryStore
from sentinel.stores.fanout import gather
from sentinel.stores.metrics import MetricsClient, StoreUnavailable, call_instant_by_name

router = APIRouter(prefix="/api/databases", tags=["databases"])


def _metric_by_comp(metrics: MetricsClient, expr: str) -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        for s in metrics.instant(expr):
            cid = s.labels.get("sentinel_component")
            if cid:
                out[cid] = s.value
    except StoreUnavailable:
        pass
    return out


@router.get("")
@cached_view(15.0)
def list_databases(
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    db_metrics = [
        "postgresql_backends",
        "postgresql_cache_hit_ratio",
        "postgresql_locks_waiting",
        "postgresql_database_size_bytes",
        "db_replication_lag_seconds",
        "db_backup_age_hours",
        "postgresql_idle_in_transaction",
    ]
    res = gather(
        {
            "states": lambda: request_states(request, datetime.now(timezone.utc)),
            "metrics": lambda: call_instant_by_name(metrics, db_metrics),
        },
        timeout_s=timeout_s,
    )
    states = {} if isinstance(res["states"], StoreUnavailable) else res["states"]
    by_name = {} if isinstance(res["metrics"], StoreUnavailable) else res["metrics"]

    def _by_comp(name: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for s in by_name.get(name, []):
            cid = s.labels.get("sentinel_component")
            if cid:
                out[cid] = s.value
        return out

    conns = _by_comp("postgresql_backends")
    cache_hit = _by_comp("postgresql_cache_hit_ratio")
    locks = _by_comp("postgresql_locks_waiting")
    sizes = _by_comp("postgresql_database_size_bytes")
    rep_lag = _by_comp("db_replication_lag_seconds")
    backup_age = _by_comp("db_backup_age_hours")
    idle_txn = _by_comp("postgresql_idle_in_transaction")

    rows = []
    for cid, comp in store.current.components.items():
        if comp.kind != "database":
            continue
        st = states.get(cid)
        rows.append(
            {
                "id": cid,
                "app": cid.split("/", 1)[0],
                "engine": getattr(comp, "engine", "postgresql"),
                "version": None,
                "status": st.status if st else "no_data",
                "connections": conns.get(cid),
                "max_connections": None,
                "cache_hit_pct": cache_hit.get(cid),
                "slow_queries_5m": None,
                "locks_waiting": locks.get(cid),
                "idle_locks": None,
                "idle_in_transaction": idle_txn.get(cid),
                "size_bytes": sizes.get(cid),
                "replication_lag_s": rep_lag.get(cid, "not_configured"),
                "backup_age_h": backup_age.get(cid, "not_configured"),
                "last_seen": st.last_seen.isoformat().replace("+00:00", "Z") if st and st.last_seen else None,
            }
        )
    return {"databases": rows}


@router.get("/{db_id:path}")
def get_database(
    db_id: str,
    request: Request,
    _user: SessionUser = Depends(require_role(Role.viewer)),
) -> dict:
    store: InventoryStore = request.app.state.inventory_store
    metrics: MetricsClient = request.app.state.metrics
    comp = store.current.components.get(db_id)
    if comp is None or comp.kind != "database":
        raise HTTPException(status_code=404, detail="Database not found")

    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=1)
    timeout_s = getattr(request.app.state.settings, "store_read_timeout_s", 15.0)
    metric_keys = (
        ("connections", "postgresql_backends"),
        ("cache_hit_pct", "postgresql_cache_hit_ratio"),
        ("locks_waiting", "postgresql_locks_waiting"),
    )
    res = gather(
        {
            key: (lambda m=metric: metrics.range(f'{m}{{sentinel_component="{db_id}"}}', start, now, 60))
            for key, metric in metric_keys
        },
        timeout_s=timeout_s,
    )
    series: dict[str, list] = {}
    for key, _ in metric_keys:
        val = res[key]
        if isinstance(val, StoreUnavailable):
            series[key] = []
        else:
            series[key] = [[int(pt[0].timestamp()), pt[1]] for s in val[:1] for pt in s.points]

    return {
        "id": db_id,
        "name": comp.name,
        "series": series,
        "tablespaces": [],
        "slow_statements": [],
    }
