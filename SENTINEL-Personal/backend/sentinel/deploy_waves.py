"""Wave planner for offline agent rollouts (canaries first, <= 20% per group)."""
from __future__ import annotations

import math

from sentinel.inventory.loader import Inventory


def split_waves(inventory: Inventory, app_id: str, size_pct: int = 10) -> list[list[str]]:
    app = inventory.apps.get(app_id)
    if app is None:
        return []

    effective_pct = min(20, max(1, size_pct))
    canaries: list[str] = []
    pools: list[list[str]] = []

    for comp in app.components:
        if comp.kind != "server" or not comp.enabled:
            continue
        if comp.probe and comp.probe.canary:
            canaries.extend(comp.hosts)
        elif comp.hosts:
            pools.append(list(comp.hosts))

    for grp in app.node_groups:
        if grp.discovery != "hosts" or not grp.enabled or not grp.hosts:
            continue
        if grp.probe and grp.probe.canary:
            canaries.extend(grp.hosts)
        else:
            pools.append(list(grp.hosts))

    waves: list[list[str]] = []
    if canaries:
        waves.append(canaries)

    if not pools:
        return waves

    # Slice each pool into chunks of at most effective_pct% (min 1) and interleave
    pool_chunks: list[list[list[str]]] = []
    for pool in pools:
        step = max(1, math.ceil(len(pool) * (effective_pct / 100.0)))
        pool_chunks.append([pool[i : i + step] for i in range(0, len(pool), step)])

    max_waves = max(len(c) for c in pool_chunks)
    for idx in range(max_waves):
        wave: list[str] = []
        for chunks in pool_chunks:
            if idx < len(chunks):
                wave.extend(chunks[idx])
        if wave:
            waves.append(wave)
    return waves
