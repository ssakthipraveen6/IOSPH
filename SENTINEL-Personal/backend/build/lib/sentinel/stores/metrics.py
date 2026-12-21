from dataclasses import dataclass
from datetime import datetime, timezone
import time

import httpx

from sentinel.envscope import combine_selectors
from sentinel.stores.nodes import NodePool
from sentinel.stores.timing import store_timing_var


class StoreUnavailable(Exception):
    """Raised when a metrics or log store cannot be reached or returns 5xx."""


@dataclass
class Sample:
    """Single instant metric sample."""

    labels: dict[str, str]
    value: float
    at: datetime
    name: str = ""
    reason: str | None = None


@dataclass
class Series:
    """Time series of metric samples."""

    labels: dict[str, str]
    points: list[tuple[datetime, float]]


class MetricsClient:
    """Read client for VictoriaMetrics PromQL HTTP API with node failover."""

    def __init__(
        self,
        base_urls: str | list[str],
        http: httpx.Client | None = None,
        token: str = "",
        auth: tuple[str, str] | None = None,
        pool: NodePool | None = None,
        connect_timeout: float = 1.5,
        read_timeout: float = 15.0,
        retry_s: float = 30.0,
        exclude_env: str | None = None,
    ) -> None:
        self._auth = auth
        self._exclude_env = exclude_env
        urls = [base_urls] if isinstance(base_urls, str) else list(base_urls)
        self.urls = [u.rstrip("/") for u in urls]
        self.base_url = self.urls[0] if self.urls else ""
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._pool = pool or NodePool(self.urls, retry_s=retry_s, all_dead_cooldown_s=5.0)
        from sentinel.net import make_client

        self._http = http or make_client(timeout=httpx.Timeout(read_timeout, connect=connect_timeout))

    def _get(self, path: str, params: dict) -> dict:
        t0 = time.perf_counter()
        try:
            last_exc: Exception | None = None
            # Environment filters (PROD/STG toggle) can list many components and hosts, too long for
            # a URL, so those requests go as a form POST, which VictoriaMetrics accepts the same way.
            use_post = any(k in params for k in ("extra_filters[]", "match[]"))
            for url in self._pool.ordered():
                try:
                    if use_post:
                        resp = self._http.post(
                            f"{url}{path}", data=params, headers=self._headers,
                            **({"auth": self._auth} if self._auth else {}),
                        )
                    else:
                        resp = self._http.get(
                            f"{url}{path}", params=params, headers=self._headers,
                            **({"auth": self._auth} if self._auth else {}),
                        )
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    self._pool.mark_failed(url)
                    last_exc = exc
                    continue
                except httpx.HTTPError as exc:
                    last_exc = exc
                    continue
                if resp.status_code >= 500:
                    self._pool.mark_failed(url)
                    last_exc = StoreUnavailable(f"Metrics store {url} returned {resp.status_code}")
                    continue
                if resp.status_code in (401, 403):
                    # A wrong or missing password must show as "store unavailable", not crash every page.
                    # Do not mark the node dead so a credential fix takes effect immediately.
                    last_exc = StoreUnavailable(f"Metrics store {url} refused the credentials ({resp.status_code})")
                    continue
                resp.raise_for_status()
                self._pool.mark_ok(url)
                return resp.json()
            if last_exc:
                raise StoreUnavailable(str(last_exc))
            if self.urls:
                raise StoreUnavailable(f"All VictoriaMetrics nodes unreachable: {', '.join(self.urls)}")
            raise StoreUnavailable("No VictoriaMetrics nodes configured")
        finally:
            timing = store_timing_var.get()
            if timing is not None:
                timing.add_vm((time.perf_counter() - t0) * 1000.0)

    def metric_names(self, extra_filters: list[str] | None = None) -> list[str]:
        """All metric names the store knows (the values of the __name__ label).

        ``extra_filters`` (series selectors such as ``{sentinel_component=~"a|b"}``) limit the
        names to series that match, for the PROD/STG toggle.
        """
        params: dict = {}
        if extra_filters:
            params["match[]"] = extra_filters
        payload = self._get("/api/v1/label/__name__/values", params)
        return sorted(str(n) for n in payload.get("data", []))

    def _apply_filters(self, extra_filters: list[str] | None) -> str | None:
        matcher = f'sentinel_env!="{self._exclude_env}"' if self._exclude_env else None
        if extra_filters:
            return combine_selectors(extra_filters, extra_matcher=matcher)
        if matcher:
            return f"{{{matcher}}}"
        return None

    def instant(self, query: str, extra_filters: list[str] | None = None, time: float | None = None) -> list[Sample]:
        params: dict = {"query": query}
        if time is not None:
            params["time"] = str(time)
        combined = self._apply_filters(extra_filters)
        if combined:
            # VictoriaMetrics joins multiple extra_filters[] with AND; combine into one OR selector.
            params["extra_filters[]"] = combined
        payload = self._get("/api/v1/query", params)
        results = payload.get("data", {}).get("result", [])
        samples: list[Sample] = []
        for item in results:
            ts, raw_val = item["value"]
            samples.append(
                Sample(
                    labels=dict(item.get("metric", {})),
                    value=float(raw_val),
                    at=datetime.fromtimestamp(float(ts), tz=timezone.utc),
                )
            )
        return samples

    def instant_by_name(
        self,
        names: list[str],
        extra_filters: list[str] | None = None,
    ) -> dict[str, list[Sample]]:
        """Fetch several instant metrics in one query and split samples by __name__."""
        unique = list(dict.fromkeys(names))
        out: dict[str, list[Sample]] = {n: [] for n in unique}
        if not unique:
            return out
        joined = "|".join(unique)
        for sample in self.instant(f'{{__name__=~"{joined}"}}', extra_filters=extra_filters):
            name = sample.labels.get("__name__", "")
            if name in out:
                out[name].append(sample)
        return out

    def range(
        self,
        query: str,
        start: datetime,
        end: datetime,
        step_seconds: int,
        extra_filters: list[str] | None = None,
    ) -> list[Series]:
        params: dict = {
            "query": query,
            "start": str(start.timestamp()),
            "end": str(end.timestamp()),
            "step": str(step_seconds),
        }
        combined = self._apply_filters(extra_filters)
        if combined:
            params["extra_filters[]"] = combined
        payload = self._get("/api/v1/query_range", params)
        results = payload.get("data", {}).get("result", [])
        series_list: list[Series] = []
        for item in results:
            points = [
                (datetime.fromtimestamp(float(ts), tz=timezone.utc), float(val))
                for ts, val in item.get("values", [])
            ]
            series_list.append(Series(labels=dict(item.get("metric", {})), points=points))
        return series_list


def call_instant_by_name(metrics: object, names: list[str], extra_filters: list[str] | None = None) -> dict[str, list[Sample]]:
    """Call ``metrics.instant_by_name`` when available, else fall back to per-name ``instant`` for test stubs."""
    fn = getattr(metrics, "instant_by_name", None)
    if callable(fn):
        return fn(names, extra_filters=extra_filters)
    return {n: metrics.instant(n) for n in names}  # type: ignore[attr-defined]


def victoria_auth(settings) -> tuple[str, str] | None:
    """Basic-auth pair for VictoriaMetrics, or None when no password secret is set."""
    import logging

    if not getattr(settings, "victoria_password_secret", ""):
        return None
    from sentinel.secrets import get_secret

    try:
        return (settings.victoria_user, get_secret(settings.victoria_password_secret))
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "VictoriaMetrics password secret %s not available (%s); metrics calls will be refused",
            settings.victoria_password_secret, type(exc).__name__,
        )
        return None
