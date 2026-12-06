"""Minimal OTLP/HTTP JSON encoder & sender using urllib.request."""
from __future__ import annotations

import json
import time
from typing import Any
import urllib.request

from sentinel_probe import __version__


def _nanos(ts: float | None = None) -> str:
    return str(int((ts or time.time()) * 1_000_000_000))


def _attrs(labels: dict[str, str]) -> list[dict[str, Any]]:
    return [{"key": k, "value": {"stringValue": str(v)}} for k, v in labels.items()]


def build_metrics_payload(
    points: list[dict[str, Any]],
    host: str,
    app: str,
    extra_resource: dict[str, str] | None = None,
) -> dict[str, Any]:
    now_ns = _nanos()
    metrics = []
    for p in points:
        metrics.append(
            {
                "name": p["name"],
                "gauge": {
                    "dataPoints": [
                        {
                            "attributes": _attrs(p.get("labels", {})),
                            "timeUnixNano": now_ns,
                            "asDouble": float(p["value"]),
                        }
                    ]
                },
            }
        )
    return {
        "resourceMetrics": [
            {
                "resource": {
                    "attributes": _attrs(
                        {
                            "host.name": host,
                            "sentinel.app": app,
                            "sentinel.probe.version": __version__,
                            **(extra_resource or {}),
                        }
                    )
                },
                "scopeMetrics": [{"scope": {"name": "sentinel-probe"}, "metrics": metrics}],
            }
        ]
    }


# OTLP severity numbers; the agent's filter/minlevel lets the probe's scope through whatever the level.
_SEVERITY_NUMBER = {"DEBUG": 5, "INFO": 9, "WARN": 13, "WARNING": 13, "ERROR": 17, "CRITICAL": 21, "FATAL": 21}


def build_logs_payload(events: list[dict[str, Any]], host: str, app: str) -> dict[str, Any]:
    now_ns = _nanos()
    records = [
        {
            "timeUnixNano": now_ns,
            "severityText": str(ev.get("severity") or "INFO").upper(),
            "severityNumber": _SEVERITY_NUMBER.get(str(ev.get("severity") or "INFO").upper(), 9),
            "body": {"stringValue": json.dumps(ev)},
            "attributes": _attrs({k: str(v) for k, v in ev.items()}),
        }
        for ev in events
    ]
    return {
        "resourceLogs": [
            {
                "resource": {"attributes": _attrs({"host.name": host, "sentinel.app": app})},
                "scopeLogs": [{"scope": {"name": "sentinel-probe"}, "logRecords": records}],
            }
        ]
    }


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float = 10.0) -> None:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout):
        pass
