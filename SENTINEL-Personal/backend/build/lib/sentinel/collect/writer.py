import logging
import httpx

from sentinel.net import make_client
from sentinel.stores.metrics import Sample

logger = logging.getLogger(__name__)


_REASON_CLASSES = (
    ("tls", ("tls_error", "ssl", "certificate")),
    ("auth_failed", ("auth_failed", "401", "403", "unauthorized", "forbidden")),
    ("dns", ("name or service not known", "nodename nor servname", "getaddrinfo", "no address associated", "name resolution", "label too long")),
    ("refused", ("refused",)),
    ("timeout", ("timed out", "timeout")),
    ("breaker_open", ("breaker_open",)),
    ("secret_missing", ("missing env secret", "secret", "not configured")),
    ("http_error", ("http ",)),
)


def reason_class(reason: str) -> str:
    """Map a free-text failure reason to a short, bounded label value."""
    low = reason.lower()
    for name, needles in _REASON_CLASSES:
        if any(n in low for n in needles):
            return name
    return "error"


def _with_reason_series(samples: list[Sample]) -> list[Sample]:
    """Add a `<name>_reason` series for failed samples so screens can say why a check failed.

    The free text is reduced to a few classes so the number of series stays small.
    """
    extra = [
        Sample(labels={**s.labels, "reason": reason_class(s.reason)}, value=1.0, at=s.at, name=f"{s.name}_reason")
        for s in samples
        if s.reason and s.name in ("url_up", "pack_up") and s.value == 0.0
    ]
    return samples + extra


def format_prometheus_text(samples: list[Sample]) -> str:
    """Format samples into Prometheus text exposition format."""
    lines: list[str] = []
    for s in _with_reason_series(samples):
        metric = s.name or s.labels.get("__name__", "sentinel_metric")
        lbls = {k: v for k, v in s.labels.items() if k != "__name__"}
        if lbls:
            inner = ",".join(f'{k}="{str(v).replace(chr(34), chr(92) + chr(34))}"' for k, v in sorted(lbls.items()))
            label_part = f"{{{inner}}}"
        else:
            label_part = ""
        ts_ms = int(s.at.timestamp() * 1000)
        lines.append(f"{metric}{label_part} {s.value} {ts_ms}")
    return "\n".join(lines) + ("\n" if lines else "")


class MetricWriter:
    """Writes samples to every VictoriaMetrics node, never raising on node failure."""

    def __init__(
        self,
        victoria_nodes: list[str],
        http: httpx.Client | None = None,
        token: str = "",
        auth: tuple[str, str] | None = None,
    ) -> None:
        self.victoria_nodes = [n.rstrip("/") for n in victoria_nodes]
        self._http = http or make_client(timeout=5.0)
        self._token = token
        self._auth = auth
        self.errors_total = 0

    def write(self, samples: list[Sample]) -> None:
        if not samples:
            return
        from sentinel.collect.labels import filter_labels

        sanitized: list[Sample] = []
        dropped_counts: dict[tuple[str, str], int] = {}
        for s in samples:
            kept, dropped = filter_labels(s.labels)
            if dropped:
                app_lbl = str(kept.get("sentinel_app") or "")
                for lbl in dropped:
                    key = (lbl, app_lbl)
                    dropped_counts[key] = dropped_counts.get(key, 0) + 1
                sanitized.append(Sample(kept, s.value, s.at, s.name, reason=s.reason))
            else:
                sanitized.append(s)
        if dropped_counts:
            ref_ts = samples[0].at
            for (lbl, app_lbl), cnt in dropped_counts.items():
                sanitized.append(
                    Sample({"label": lbl, "sentinel_app": app_lbl}, float(cnt), ref_ts, "sentinel_label_dropped_total")
                )
        body = format_prometheus_text(sanitized)
        headers = {"Content-Type": "text/plain"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        for node in self.victoria_nodes:
            try:
                resp = self._http.post(
                    f"{node}/api/v1/import/prometheus",
                    content=body,
                    headers=headers,
                    **({"auth": self._auth} if self._auth else {}),
                )
                if resp.status_code >= 400:
                    self.errors_total += 1
                    logger.warning("VictoriaMetrics %s returned %s", node, resp.status_code)
            except httpx.HTTPError as exc:
                self.errors_total += 1
                logger.warning("VictoriaMetrics %s write failed: %s", node, exc)
