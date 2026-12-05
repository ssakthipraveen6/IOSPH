from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import threading
from typing import Any
import time
import uuid

from sentinel.stores.metrics import Sample
from sentinel.stores.timing import StoreTiming, store_timing_var

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter with service and request_id."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(service: str, log_dir: Path | None = None, level: int = logging.INFO) -> None:
    """Configure root logger with JSON stdout and optional rotating file handler."""
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)

    fmt = JsonFormatter(service)
    stream_h = logging.StreamHandler(sys.stdout)
    stream_h.setFormatter(fmt)
    root.addHandler(stream_h)

    if log_dir is not None:
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        file_h = RotatingFileHandler(
            log_dir / f"sentinel-{service}.log",
            maxBytes=50 * 1024 * 1024,
            backupCount=10,
            encoding="utf-8",
        )
        file_h.setFormatter(fmt)
        root.addHandler(file_h)

    # HTTP client libraries log every request at INFO; at 1000+ servers that floods the log files.
    for noisy in ("httpx", "httpcore", "urllib3", "urllib3.connectionpool", "clickhouse_connect"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class ApiMetricsCollector:
    """In-memory buffer of API request metrics flushed to VictoriaMetrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total: dict[tuple[str, str, int], int] = {}
        self.duration_sum_ms: dict[tuple[str, str], float] = {}
        self.duration_count: dict[tuple[str, str], int] = {}

    def record(self, method: str, path: str, status: int, duration_ms: float) -> None:
        with self._lock:
            k = (method, path, status)
            self.requests_total[k] = self.requests_total.get(k, 0) + 1
            dk = (method, path)
            self.duration_sum_ms[dk] = self.duration_sum_ms.get(dk, 0.0) + duration_ms
            self.duration_count[dk] = self.duration_count.get(dk, 0) + 1

    def drain_samples(self, now: datetime | None = None) -> list[Sample]:
        ts = now or datetime.now(timezone.utc)
        samples: list[Sample] = []
        with self._lock:
            for (method, path, status), count in self.requests_total.items():
                samples.append(
                    Sample(
                        name="sentinel_api_requests_total",
                        labels={"method": method, "path": path, "status": str(status)},
                        value=float(count),
                        at=ts,
                    )
                )
                if status >= 500:
                    samples.append(
                        Sample(
                            name="sentinel_api_errors_total",
                            labels={"method": method, "path": path, "status": str(status)},
                            value=float(count),
                            at=ts,
                        )
                    )
            for (method, path), total_ms in self.duration_sum_ms.items():
                cnt = max(1, self.duration_count.get((method, path), 1))
                samples.append(
                    Sample(
                        name="sentinel_api_request_duration_ms",
                        labels={"method": method, "path": path},
                        value=round(total_ms / cnt, 2),
                        at=ts,
                    )
                )
            self.duration_sum_ms.clear()
            self.duration_count.clear()
        return samples


class RequestObservabilityMiddleware:
    """Pure ASGI middleware: propagate X-Request-ID, Server-Timing, Cache-Control, and API metrics."""

    def __init__(self, app: Any, collector: ApiMetricsCollector, slow_request_ms: float = 1000.0) -> None:
        self.app = app
        self.collector = collector
        self.slow_request_ms = slow_request_ms
        self._slow_logger = logging.getLogger(__name__)

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_id = None
        for key, value in scope.get("headers") or []:
            if key.decode("latin-1").lower() == "x-request-id":
                req_id = value.decode("latin-1") or None
                break
        if not req_id:
            req_id = uuid.uuid4().hex[:12]

        token = request_id_var.set(req_id)
        timing = StoreTiming()
        timing_token = store_timing_var.set(timing)
        t0 = time.perf_counter()
        status = 500
        path_raw = scope.get("path", "")
        is_api = path_raw.startswith("/api/") or path_raw == "/api"

        async def send_with_observability(message: dict) -> None:
            nonlocal status
            if message.get("type") == "http.response.start":
                status = int(message.get("status", 500))
                dur_ms = (time.perf_counter() - t0) * 1000.0
                vm_ms, vm_calls, ch_ms, ch_calls = timing.snapshot()
                server_timing = (
                    f'total;dur={dur_ms:.1f}, '
                    f'vm;dur={vm_ms:.1f};desc="{vm_calls} calls", '
                    f'ch;dur={ch_ms:.1f};desc="{ch_calls} calls"'
                )
                headers: list[tuple[bytes, bytes]] = [
                    (k, v)
                    for k, v in (message.get("headers") or [])
                    if k.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", req_id.encode("latin-1")))
                headers.append((b"server-timing", server_timing.encode("latin-1")))
                if is_api and not any(k.lower() == b"cache-control" for k, _ in headers):
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_observability)
        finally:
            dur_ms = (time.perf_counter() - t0) * 1000.0
            # Label by route template (/api/problems/{prob_id}), not the raw URL, so ids
            # do not create a new series each. The UI's pages and files are not counted.
            template = getattr(scope.get("route"), "path", None)
            if template and "{full_path" not in template:
                self.collector.record(scope.get("method", "GET"), template, status, dur_ms)
            if dur_ms >= self.slow_request_ms:
                vm_ms, vm_calls, ch_ms, ch_calls = timing.snapshot()
                self._slow_logger.warning(
                    "Slow request %s %s: %.1fms (vm=%.1fms/%d, ch=%.1fms/%d)",
                    scope.get("method", "GET"),
                    template or path_raw,
                    dur_ms,
                    vm_ms,
                    vm_calls,
                    ch_ms,
                    ch_calls,
                )
            store_timing_var.reset(timing_token)
            request_id_var.reset(token)


class ApiMetricsFlusher:
    """Writes the API's own request metrics to VictoriaMetrics once a minute.

    Each API node labels its series with ``instance`` so the two sites do not
    overwrite each other. Started and stopped with the API process.
    """

    def __init__(self, collector: ApiMetricsCollector, writer: Any, instance: str, interval_s: float = 60.0) -> None:
        self.collector = collector
        self.writer = writer
        self.instance = instance
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def flush(self, now: datetime | None = None) -> int:
        samples = self.collector.drain_samples(now)
        for smp in samples:
            smp.labels["instance"] = self.instance
        try:
            self.writer.write(samples)
        except Exception as exc:  # never let metrics break the API
            logging.getLogger(__name__).warning("API metrics flush failed: %s", exc)
        return len(samples)

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            self.flush()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="api-metrics-flush", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        self.flush()
