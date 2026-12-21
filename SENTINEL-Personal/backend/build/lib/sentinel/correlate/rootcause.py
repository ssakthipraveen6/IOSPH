"""Root-cause ranking from anomaly timing along the dependency map (Step 4 / A7)."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sentinel.inventory.depmap import DependencyMap, avi_node, host_node, nas_node


@dataclass(frozen=True)
class RankedCause:
    node: str
    score: float
    first_anomaly_at: datetime
    signals: list[str]
    change: str | None
    evidence: str


def _node_for_anomaly(anom: Any) -> str:
    kind = getattr(anom, "entity_kind", "")
    entity = getattr(anom, "entity", "")
    app = getattr(anom, "app", "")
    if kind == "host":
        return host_node(entity)
    if kind == "avi_vs":
        return avi_node(entity)
    if kind == "nas":
        return nas_node(entity)
    if "/" in entity:
        return entity
    return f"app:{app}" if app else entity


def _walk_downstream(start_node: str, dep_map: DependencyMap, max_depth: int = 4) -> set[str]:
    adj: dict[str, list[str]] = {}
    for e in getattr(dep_map, "links", None) or getattr(dep_map, "edges", []):
        src = e.src if hasattr(e, "src") else e[0]
        dst = e.dst if hasattr(e, "dst") else e[1]
        adj.setdefault(src, []).append(dst)

    visited: set[str] = {start_node}
    q: deque[tuple[str, int]] = deque([(start_node, 0)])
    while q:
        cur, d = q.popleft()
        if d >= max_depth:
            continue
        for nxt in adj.get(cur, []):
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, d + 1))
    return visited


def rank(
    start_node: str,
    dep_map: DependencyMap,
    anomalies: list[Any],
    changes: list[Any],
    window: timedelta = timedelta(minutes=60),
) -> list[RankedCause]:
    """Walk down from ``start_node`` (depth 4) and rank nodes with anomalies by earliness, score, signals, and changes."""
    reachable = _walk_downstream(start_node, dep_map, max_depth=4)
    by_node: dict[str, list[Any]] = {}
    app_earliest: datetime | None = None

    for a in anomalies:
        node = _node_for_anomaly(a)
        started = a.started
        if node == start_node or (
            start_node.startswith("app:")
            and getattr(a, "app", "") == start_node.split(":", 1)[1]
            and getattr(a, "entity_kind", "") in ("app", "url", "avi_vs")
        ):
            if app_earliest is None or started < app_earliest:
                app_earliest = started
        if node in reachable:
            by_node.setdefault(node, []).append(a)

    if not by_node:
        return []

    ref_time = app_earliest or max(a.started for items in by_node.values() for a in items)
    # Build quick lookup for changes within window
    recent_changes: list[tuple[str, str]] = []
    for ch in changes:
        ch_at = getattr(ch, "at", None) or getattr(ch, "planned_start", None) or getattr(ch, "actual_start", None)
        if ch_at is not None and abs((ref_time - ch_at).total_seconds()) <= window.total_seconds():
            target = str(getattr(ch, "host", None) or getattr(ch, "ci", None) or "")
            label = str(getattr(ch, "number", None) or getattr(ch, "path", None) or "change")
            if target:
                recent_changes.append((target, label))

    ranked: list[RankedCause] = []
    for node, items in by_node.items():
        first_at = min(a.started for a in items)
        lead_min = max(0.0, (ref_time - first_at).total_seconds() / 60.0)
        peak = max(float(getattr(a, "peak_score", 0.0)) for a in items)
        signals = sorted({str(a.signal) for a in items})
        node_short = node.split(":", 1)[-1]
        matched_chg = next((lbl for tgt, lbl in recent_changes if tgt in node or node_short in tgt), None)

        score_val = round(lead_min * 0.5 + min(peak, 20.0) * 0.3 + len(signals) * 2.0 + (2.0 if matched_chg else 0.0), 2)
        when_s = first_at.strftime("%H:%M")
        if lead_min >= 1.0:
            ev = f"{signals[0]} on {node_short} started {when_s}, {lead_min:.0f} min before {start_node.split(':', 1)[-1]}"
        else:
            ev = f"{signals[0]} on {node_short} at {when_s} (score {peak:.1f})"
        if matched_chg:
            ev += f" near change {matched_chg}"

        ranked.append(
            RankedCause(
                node=node,
                score=score_val,
                first_anomaly_at=first_at,
                signals=signals,
                change=matched_chg,
                evidence=ev,
            )
        )

    ranked.sort(key=lambda r: (-r.score, r.first_anomaly_at))
    return ranked


def build_diagnosis_evidence(
    candidate: RankedCause | Any | None,
    *,
    deps_normal: tuple[str, ...] | list[str] = (),
    deps_unknown: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Build structured diagnosis evidence for a ranked root-cause candidate.

    Confidence formula (deterministic, backwards-compatible):
      - If ``candidate`` is ``None``, returns ``"low"``.
      - Base points = 0
      - ``+2`` when the candidate has non-empty ``evidence`` and at least 1 signal
      - ``+1`` when the candidate has 2 or more distinct signals
      - ``+1`` when the candidate is correlated with a recent ``change``
      - ``+1`` when ``candidate.score >= 5.0``
      - ``-1`` per entry in ``deps_unknown`` (capped at ``-2``)
      - Thresholds: ``>= 4`` -> ``"high"``, ``>= 2`` -> ``"medium"``, else ``"low"``.

    Returns ``{"confidence", "evidence", "counter_evidence", "data_gaps"}``.
    """
    normal_list = [str(d) for d in deps_normal]
    unknown_list = [str(d) for d in deps_unknown]

    counter_evidence = [f"{d} reported normal (no matching anomaly)" for d in normal_list]
    data_gaps = [f"{d} telemetry unknown or unavailable" for d in unknown_list]

    if candidate is None:
        return {
            "confidence": "low",
            "evidence": [],
            "counter_evidence": counter_evidence,
            "data_gaps": ["No anomalous candidate found in dependency graph", *data_gaps],
        }

    evidence: list[str] = []
    ev_text = str(getattr(candidate, "evidence", "") or "").strip()
    if ev_text:
        evidence.append(ev_text)

    signals = list(getattr(candidate, "signals", None) or [])
    if len(signals) >= 2:
        evidence.append(f"{len(signals)} correlated signals: {', '.join(str(s) for s in signals)}")

    change = getattr(candidate, "change", None)
    if change:
        evidence.append(f"Correlated with recent change {change}")

    raw_score = float(getattr(candidate, "score", 0.0) or 0.0)

    points = 0
    if ev_text and signals:
        points += 2
    if len(signals) >= 2:
        points += 1
    if change:
        points += 1
    if raw_score >= 5.0:
        points += 1
    points -= min(len(unknown_list), 2)

    if points >= 4:
        confidence = "high"
    elif points >= 2:
        confidence = "medium"
    else:
        confidence = "low"

    return {
        "confidence": confidence,
        "evidence": evidence,
        "counter_evidence": counter_evidence,
        "data_gaps": data_gaps,
    }
