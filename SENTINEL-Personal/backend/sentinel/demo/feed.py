"""Worker job that writes stg_demo metrics into VictoriaMetrics (with 30-day backfill on first run)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sentinel.demo.catalog import generate_all
from sentinel.inventory.loader import Inventory, InventoryStore
from sentinel.stores.metrics import StoreUnavailable

_DEMO_STORE: InventoryStore | None = None
_DEMO_DIR: Path | None = None


def _get_demo_inventory(demo_dir: Path) -> Inventory:
    global _DEMO_STORE, _DEMO_DIR
    if _DEMO_STORE is None or _DEMO_DIR != demo_dir:
        _DEMO_STORE = InventoryStore(demo_dir, default_env="stg_demo")
        _DEMO_STORE.reload()
        _DEMO_DIR = demo_dir
    return _DEMO_STORE.everything


def demo_feed(ctx: Any) -> None:
    """Write one minute of demo series for every item in inventory-demo/. On the first run
    (no sentinel_demo_feed_last_run series yet) back-fill demo_backfill_days at 5-minute steps,
    in batches of 50k samples, so charts, capacity forecasts and SLOs have history."""
    if not getattr(ctx.settings, "demo_env", False):
        return
    inv = _get_demo_inventory(ctx.settings.demo_inventory_dir)
    now: datetime = getattr(ctx, "now", None) or datetime.now(timezone.utc)

    needs_backfill = False
    if ctx.metrics is not None:
        try:
            existing = ctx.metrics.instant("sentinel_demo_feed_last_run")
            needs_backfill = len(existing) == 0
        except StoreUnavailable:
            needs_backfill = False

    if needs_backfill:
        days = max(1, int(getattr(ctx.settings, "demo_backfill_days", 30)))
        step = timedelta(minutes=5)
        cursor = now - timedelta(days=days)
        batch: list = []
        while cursor <= now:
            batch.extend(generate_all(inv, cursor, now=now))
            if len(batch) >= 50_000:
                ctx.writer.write(batch)
                batch.clear()
            cursor += step
        if batch:
            ctx.writer.write(batch)
        return

    samples = generate_all(inv, now, now=now)
    if samples:
        ctx.writer.write(samples)
