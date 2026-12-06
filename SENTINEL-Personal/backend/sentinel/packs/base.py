from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Protocol

import httpx
import yaml

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.breaker import BreakerOpen
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile, NodeGroup
from sentinel.stores.metrics import Sample


@dataclass
class PackCheck:
    """Result of a pack healthcheck."""

    ok: bool
    state: str
    detail: str


@dataclass
class LicenceInfo:
    """Licence expiry and seat usage."""

    product: str
    days_left: int
    seats_used: int = 0
    seats_total: int = 0
    expires_at: datetime | None = None
    source: Literal["api", "check"] = "api"


@dataclass
class Member:
    """A discovered member of a node group."""

    name: str
    state: Literal["online", "offline", "busy", "idle"]
    labels: dict[str, str] = field(default_factory=dict)
    last_seen: datetime | None = None


@dataclass
class KeySignal:
    """A key performance signal for an application."""

    id: str
    title: str
    promql: str
    unit: str = ""
    direction: Literal["higher_is_worse", "lower_is_worse"] = "higher_is_worse"
    warn: float | None = None
    crit: float | None = None
    pinned: bool = True
    source: Literal["pack", "yaml"] = "pack"


@dataclass
class LogPattern:
    """A crucial log pattern to watch for an application."""

    id: str
    title: str
    match: str
    severity: Literal["warning", "critical"] = "warning"
    min_count_5m: int = 1
    hint: str = ""


class AppPack(Protocol):
    """Protocol for tool-specific monitoring packs."""

    def signals(self, app: AppFile) -> dict[str, str]: ...
    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck: ...
    def poll(
        self,
        app: AppFile,
        http: httpx.Client,
        get_secret: Callable[[str], str],
        breakers: BreakerRegistry | None = None,
    ) -> list[Sample]: ...
    def default_rules(self) -> list[AlertRule]: ...
    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None: ...
    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None: ...
    def group_members(
        self,
        app: AppFile,
        group: NodeGroup,
        http: httpx.Client,
        get_secret: Callable[[str], str],
    ) -> list[Member] | None: ...
    def key_signals(self, app: AppFile) -> list[KeySignal]: ...
    def log_patterns(self, app: AppFile) -> list[LogPattern]: ...


_REGISTRY: dict[str, AppPack] = {}


def register_pack(app_id: str, pack: AppPack) -> None:
    _REGISTRY[app_id] = pack


def pack_for(app_id: str) -> AppPack:
    if app_id not in _REGISTRY:
        import importlib

        try:
            importlib.import_module(f"sentinel.packs.{app_id}.poller")
        except ImportError:
            pass
    if app_id in _REGISTRY:
        return _REGISTRY[app_id]
    from sentinel.packs.generic.poller import GenericPack

    return GenericPack()


def load_rules_yaml(path: Path) -> list[AlertRule]:
    """Load AlertRule list from a pack's rules.yaml file."""
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [AlertRule(**item) for item in raw]


def load_log_patterns_yaml(path: Path) -> list[LogPattern]:
    """Load LogPattern list from a pack's logpatterns.yaml file."""
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [LogPattern(**item) for item in raw]


def apply_signal_overrides(signals: list[KeySignal], app: AppFile) -> list[KeySignal]:
    """Apply per-app YAML signal overrides (enabled, warn, crit, title, pinned)."""
    out: list[KeySignal] = []
    for sig in signals:
        ov = app.signals.get(sig.id)
        if ov is not None and ov.enabled is False:
            continue
        if ov is not None:
            out.append(
                KeySignal(
                    id=sig.id,
                    title=ov.title if ov.title is not None else sig.title,
                    promql=sig.promql,
                    unit=sig.unit,
                    direction=sig.direction,
                    warn=ov.warn if ov.warn is not None else sig.warn,
                    crit=ov.crit if ov.crit is not None else sig.crit,
                    pinned=ov.pinned if ov.pinned is not None else sig.pinned,
                    source="yaml",
                )
            )
        else:
            out.append(sig)
    return out


def apply_log_pattern_overrides(patterns: list[LogPattern], app: AppFile) -> list[LogPattern]:
    """Apply per-app YAML log pattern overrides (enabled, severity, min_count_5m)."""
    out: list[LogPattern] = []
    for pat in patterns:
        ov = app.log_patterns.get(pat.id)
        if ov is not None and ov.enabled is False:
            continue
        if ov is not None:
            out.append(
                LogPattern(
                    id=pat.id,
                    title=pat.title,
                    match=pat.match,
                    severity=ov.severity if ov.severity is not None else pat.severity,
                    min_count_5m=ov.min_count_5m if ov.min_count_5m is not None else pat.min_count_5m,
                    hint=pat.hint,
                )
            )
        else:
            out.append(pat)
    return out


def signal_alert_rules(signals: list[KeySignal], app: AppFile) -> list[AlertRule]:
    """Convert KeySignal warn/crit thresholds into AlertRule objects."""
    rules: list[AlertRule] = []
    for sig in signals:
        op = "<" if sig.direction == "lower_is_worse" else ">"
        for sev, thresh in (("warning", sig.warn), ("critical", sig.crit)):
            if thresh is None:
                continue
            rules.append(
                AlertRule(
                    id=f"{app.app}_signal_{sig.id}_{sev}",
                    name=f"{app.name}: {sig.title} ({sev})",
                    kind="threshold",
                    query=sig.promql,
                    op=op,  # type: ignore[arg-type]
                    threshold=float(thresh),
                    for_s=300,
                    severity=sev,  # type: ignore[arg-type]
                    scope={"app": app.app, "signal": f"{app.app}/{sig.id}"},
                )
            )
    return rules


def app_down_rules(app: AppFile, signals: list[KeySignal] | None = None) -> list[AlertRule]:
    """The "app is down" rules every enabled app gets, whatever its pack.

    Each query is scoped to the app's own series, so one app being down never fires another app's rule.
    """
    rules = [
        AlertRule(
            id=f"{app.app}_api_down",
            name=f"{app.name}: API unreachable",
            kind="threshold",
            query=f'min(pack_up{{sentinel_app="{app.app}"}})',
            op="<",
            threshold=1.0,
            for_s=180,
            severity="critical",
            scope={"app": app.app},
        )
    ]
    has_url_signal = any("url_up" in s.promql for s in (signals or []))
    if not has_url_signal and any(c.kind == "url" for c in app.components):
        rules.append(
            AlertRule(
                id=f"{app.app}_url_down",
                name=f"{app.name}: every health URL unreachable",
                kind="threshold",
                query=f'max(url_up{{sentinel_app="{app.app}"}})',
                op="<",
                threshold=1.0,
                for_s=180,
                severity="critical",
                scope={"app": app.app},
            )
        )
    return rules


def resolve_url_and_auth(
    app: AppFile,
    get_secret: Callable[[str], str],
) -> tuple[str | None, dict[str, str], tuple[str, str] | None]:
    """Return (base_url, headers, basic_auth) from the app's url component."""
    comp = next((c for c in app.components if c.kind == "url" and c.hosts), None)
    if comp is None:
        return None, {}, None
    base_url = comp.hosts[0].rstrip("/")
    headers: dict[str, str] = {}
    auth: tuple[str, str] | None = None
    if comp.secret:
        val = get_secret(comp.secret)
        if ":" in val:
            user, tok = val.split(":", 1)
            auth = (user, tok)
        elif val:
            headers["Authorization"] = f"Bearer {val}"
    return base_url, headers, auth


def safe_poll(
    app: AppFile,
    base_url: str | None,
    fn: Callable[[], list[Sample]],
    breakers: BreakerRegistry | None = None,
) -> list[Sample]:
    """Execute pack poll with breaker and standardized error samples."""
    now = datetime.now(timezone.utc)
    if not base_url:
        return []
    try:
        if breakers is not None:
            return breakers.get("pack", base_url).call(fn)
        return fn()
    except BreakerOpen:
        return [
            Sample(
                {"sentinel_app": app.app, "state": "breaker_open"},
                0.0,
                now,
                "pack_up",
                reason="breaker_open",
            )
        ]
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            return [
                Sample(
                    {"sentinel_app": app.app, "state": "auth_failed"},
                    0.0,
                    now,
                    "pack_up",
                    reason="auth_failed",
                )
            ]
        return [
            Sample(
                {"sentinel_app": app.app, "state": "error"},
                0.0,
                now,
                "pack_up",
                reason=f"HTTP {exc.response.status_code}",
            )
        ]
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        return [
            Sample(
                {"sentinel_app": app.app, "state": "unreachable"},
                0.0,
                now,
                "pack_up",
                reason=str(exc),
            )
        ]
    except Exception as exc:
        return [
            Sample(
                {"sentinel_app": app.app, "state": "error"},
                0.0,
                now,
                "pack_up",
                reason=str(exc),
            )
        ]


def http_check(
    app: AppFile,
    http: httpx.Client,
    get_secret: Callable[[str], str],
    path: str,
    not_configured: str,
    ok_status: tuple[int, int] = (200, 200),
    body_contains: str | None = None,
) -> PackCheck:
    """Shared pack health check: GET <app URL><path> with the app's auth.

    Healthy when the status is within ``ok_status`` (inclusive) and, if given, the body contains
    ``body_contains``. No URL gives ``not_configured``; a connection error gives ``error``."""
    base, headers, auth = resolve_url_and_auth(app, get_secret)
    if not base:
        return PackCheck(True, "not_configured", not_configured)
    try:
        resp = http.get(f"{base}{path}", headers=headers, auth=auth)
    except httpx.HTTPError as exc:
        return PackCheck(False, "error", str(exc))
    ok = ok_status[0] <= resp.status_code <= ok_status[1] and (body_contains is None or body_contains in resp.text)
    return PackCheck(ok, "ok" if ok else "error", f"HTTP {resp.status_code}")
