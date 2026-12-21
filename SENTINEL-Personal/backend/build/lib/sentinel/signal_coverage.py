"""Golden-signal coverage: does each app's key-signal metric have data, and can it ever get some?

Pack key signals (``AppPack.key_signals``) name metrics such as
``bitbucket_mirror_sync_lag_seconds``. Some are written by SENTINEL's own pollers; others only
exist when the app exposes them through a JMX or Prometheus exporter that the gateway scrapes.
Without that exporter the signal's tile and its alert rules stay empty forever, so the Data
readiness page lists every signal with its state:

    ok              every metric the signal reads has data
    no_data         a SENTINEL collector writes it, but nothing has arrived yet
    needs_exporter  no SENTINEL collector writes it: add an exporter scrape for the app
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re
from typing import Any, Iterable

_PKG = Path(__file__).resolve().parent
# Where SENTINEL's own collectors name the metrics they write.
_PRODUCER_DIRS = ("packs", "collect", "jobs", "health", "fleet.py", "logging_setup.py")
# Written by the agent (hostmetrics, the collector itself) or the probe, not by Python code.
_AGENT_PREFIXES = ("system_", "process_", "otelcol_", "sentinel_probe_")

_PROMQL_WORDS = {
    "sum", "avg", "min", "max", "count", "rate", "irate", "increase", "by", "without", "on", "ignoring",
    "group_left", "group_right", "and", "or", "unless", "bool", "offset", "histogram_quantile", "topk",
    "bottomk", "quantile", "stddev", "stdvar", "abs", "clamp_min", "clamp_max", "clamp", "time", "vector",
    "scalar", "absent", "delta", "deriv", "label_replace", "label_join", "avg_over_time", "max_over_time",
    "min_over_time", "sum_over_time", "count_over_time", "last_over_time", "present_over_time",
    "quantile_over_time", "timestamp", "round", "ceil", "floor", "sort", "sort_desc", "le", "inf", "nan",
}
_IDENT = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
_LABELS = re.compile(r"\{[^}]*\}")
_DURATION = re.compile(r"\[[^\]]*\]")
_GROUPING = re.compile(r"\b(?:by|without|on|ignoring|group_left|group_right)\s*\([^)]*\)")
_QUOTED = re.compile(r"""["']([a-z][a-z0-9_]{3,})["']""")


def metrics_in(promql: str) -> list[str]:
    """Metric names a PromQL expression reads (label matchers, ranges and functions removed)."""
    text = _DURATION.sub(" ", _LABELS.sub(" ", promql))
    text = _GROUPING.sub(" ", text)
    text = re.sub(r"\b\d+(\.\d+)?\b", " ", text)
    names = [t for t in _IDENT.findall(text) if t.lower() not in _PROMQL_WORDS]
    return list(dict.fromkeys(names))


@lru_cache(maxsize=1)
def producer_names() -> frozenset[str]:
    """Metric names that appear as quoted strings in SENTINEL's collector code."""
    found: set[str] = set()
    for rel in _PRODUCER_DIRS:
        root = _PKG / rel
        files: Iterable[Path] = [root] if root.is_file() else root.rglob("*.py") if root.is_dir() else []
        for f in files:
            try:
                found.update(_QUOTED.findall(f.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    return frozenset(found)


def is_produced(metric: str) -> bool:
    return metric.startswith(_AGENT_PREFIXES) or metric in producer_names()


def coverage(inventory: Any, present: set[str] | None, switches: Any = None) -> list[dict]:
    """One row per enabled app and key signal. ``present`` None = the metrics store is down."""
    from sentinel.packs.base import pack_for

    rows: list[dict] = []
    for app_id, app in sorted(inventory.apps.items()):
        if not app.enabled or (switches is not None and not switches.is_on("app", app_id)):
            continue
        try:
            signals = pack_for(app.pack or app_id).key_signals(app)
        except Exception:  # noqa: BLE001 - one broken pack must not hide the others
            continue
        for sig in signals:
            names = metrics_in(sig.promql)
            missing = [m for m in names if present is None or m not in present]
            no_producer = [m for m in missing if not is_produced(m)]
            if not missing:
                state, reason, fix = "ok", "Data arrives", ""
            elif no_producer:
                state = "needs_exporter"
                reason = f"No SENTINEL collector writes {', '.join(no_producer)}"
                if all(m.startswith("kube_") for m in no_producer):
                    fix = "Run kube-state-metrics in the cluster and add a scrape job for it to the gateway"
                else:
                    fix = (
                        f"Expose {', '.join(no_producer)} from {app.name} (JMX or Prometheus exporter) and add "
                        "a scrape job for it to the gateway, or remove the signal from the app YAML"
                    )
            else:
                state = "no_data"
                reason = f"No samples of {', '.join(missing)} yet" + (" (metrics store down)" if present is None else "")
                fix = "Check the app's row above (API URL, token secret) and the worker log"
            rows.append({
                "app": app_id, "signal": sig.id, "title": sig.title, "metrics": names,
                "state": state, "reason": reason, "fix": fix, "source": sig.source,
            })
    return rows


def summary(rows: list[dict]) -> dict[str, int]:
    out = {"ok": 0, "no_data": 0, "needs_exporter": 0}
    for r in rows:
        out[r["state"]] = out.get(r["state"], 0) + 1
    return out
