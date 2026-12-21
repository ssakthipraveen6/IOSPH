"""PostgreSQL top-query delta collection from pg_stat_statements (Step 3 / B3)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import logging

from sqlalchemy import Float, Index, Integer, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from sentinel.db import Base, UtcDateTime
from sentinel.jobs.common import _ctx_switches, _mark_not_configured
from sentinel.secrets import SecretMissing, get_secret
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

logger = logging.getLogger(__name__)


class DbQueryStatRow(Base):
    """Per-bucket delta of a pg_stat_statements query (migration 0025)."""

    __tablename__ = "db_query_stats"
    __table_args__ = (Index("ix_db_query_stats_comp_bucket", "component_id", "bucket"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    component_id: Mapped[str] = mapped_column(Text, nullable=False)
    app: Mapped[str] = mapped_column(Text, nullable=False)
    queryid: Mapped[str] = mapped_column(Text, nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    bucket: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mean_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rows_returned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shared_blks_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


@dataclass(frozen=True)
class QueryDelta:
    queryid: str
    query_text: str
    calls: int
    total_ms: float
    mean_ms: float
    rows_returned: int
    shared_blks_read: int


def compute_deltas(
    prev: dict[str, tuple[int, float, int, int]],
    current: list[tuple[str, str, int, float, int, int]],
    top_n: int = 50,
) -> tuple[list[QueryDelta], dict[str, tuple[int, float, int, int]]]:
    """Compute positive deltas since ``prev``; resets (counter decreased) skip one interval."""
    new_state: dict[str, tuple[int, float, int, int]] = {}
    deltas: list[QueryDelta] = []
    for qid, qtext, calls, total_ms, rows, blks in current:
        qid_s = str(qid)
        new_state[qid_s] = (int(calls), float(total_ms), int(rows), int(blks))
        if qid_s not in prev:
            continue
        p_calls, p_total, p_rows, p_blks = prev[qid_s]
        if calls < p_calls or total_ms < p_total:
            # pg_stat_statements was reset; skip this interval cleanly.
            continue
        d_calls = int(calls) - p_calls
        d_total = float(total_ms) - p_total
        if d_calls <= 0 and d_total <= 0:
            continue
        d_rows = max(0, int(rows) - p_rows)
        d_blks = max(0, int(blks) - p_blks)
        mean = (d_total / d_calls) if d_calls > 0 else 0.0
        deltas.append(
            QueryDelta(
                queryid=qid_s,
                query_text=str(qtext)[:500],
                calls=d_calls,
                total_ms=round(d_total, 2),
                mean_ms=round(mean, 2),
                rows_returned=d_rows,
                shared_blks_read=d_blks,
            )
        )
    deltas.sort(key=lambda d: d.total_ms, reverse=True)
    return deltas[:top_n], new_state


def _run_db_queries(ctx: JobContext) -> None:
    """Collect top PostgreSQL query deltas from pg_stat_statements (every 300 s)."""
    if ctx.engine is None:
        _mark_not_configured(ctx, "db_queries")
        return
    sw = _ctx_switches(ctx)
    if not sw.is_on("collector", "db_queries"):
        return

    inv = ctx.inventory_store.current
    pg_comps = [
        (cid, comp)
        for cid, comp in inv.components.items()
        if comp.kind == "database" and comp.enabled and getattr(comp, "engine", None) == "postgresql"
    ]
    if not pg_comps:
        return

    try:
        import psycopg
    except ImportError:
        _mark_not_configured(ctx, "db_queries")
        return

    prev_map: dict[str, dict[str, tuple[int, float, int, int]]] = ctx.state.setdefault("db_query_prev", {})
    samples: list[Sample] = []

    with Session(ctx.engine) as s:
        for cid, comp in pg_comps:
            if not sw.is_on("component", cid) or not comp.hosts:
                continue
            app_id = cid.split("/", 1)[0]
            try:
                pw = get_secret(comp.secret) if comp.secret else ""
            except SecretMissing:
                _mark_not_configured(ctx, "db_queries")
                continue
            host = comp.hosts[0]
            port = getattr(comp, "port", None) or 5432
            dbname = getattr(comp, "database", None) or "postgres"
            try:
                with psycopg.connect(
                    host=host,
                    port=port,
                    dbname=dbname,
                    user="sentinel_ro",
                    password=pw,
                    connect_timeout=5,
                    options="-c statement_timeout=10000 -c default_transaction_read_only=on",
                ) as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT queryid::text, left(query, 500), calls, total_exec_time, rows, shared_blks_read "
                            "FROM pg_stat_statements "
                            "WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())"
                        )
                        raw_rows = cur.fetchall()
            except Exception as exc:
                logger.debug("db_queries skipped %s: %s", cid, exc)
                continue

            deltas, next_prev = compute_deltas(prev_map.get(cid, {}), raw_rows, top_n=50)
            prev_map[cid] = next_prev
            for idx, d in enumerate(deltas):
                rid = hashlib.sha1(f"{cid}|{d.queryid}|{ctx.now.isoformat()}".encode("utf-8")).hexdigest()[:24]
                s.add(
                    DbQueryStatRow(
                        id=f"dbq-{rid}",
                        component_id=cid,
                        app=app_id,
                        queryid=d.queryid,
                        query_text=d.query_text,
                        bucket=ctx.now,
                        calls=d.calls,
                        total_ms=d.total_ms,
                        mean_ms=d.mean_ms,
                        rows_returned=d.rows_returned,
                        shared_blks_read=d.shared_blks_read,
                    )
                )
                if idx < 10:
                    samples.append(
                        Sample(
                            labels={"sentinel_app": app_id, "component": cid, "queryid": d.queryid},
                            value=d.mean_ms,
                            at=ctx.now,
                            name="db_query_mean_ms",
                        )
                    )
        s.commit()

    if samples:
        ctx.writer.write(samples)
