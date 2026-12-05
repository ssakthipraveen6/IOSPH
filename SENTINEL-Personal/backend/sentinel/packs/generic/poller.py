from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
import httpx

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile, NodeGroup
from sentinel.packs.base import KeySignal, LicenceInfo, LogPattern, Member, PackCheck, apply_log_pattern_overrides, apply_signal_overrides, load_rules_yaml, resolve_url_and_auth, safe_poll
from sentinel.packs.generic.signals import SIGNALS
from sentinel.stores.metrics import Sample


class GenericPack:
    """Default pack for any app without a dedicated integration."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return dict(SIGNALS)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return PackCheck(True, "not_configured", "No URL configured")
        resp = http.get(f"{base}/", headers=headers, auth=auth)
        ok = 200 <= resp.status_code <= 399
        return PackCheck(ok, "ok" if ok else "error", f"HTTP {resp.status_code}")

    def poll(
        self,
        app: AppFile,
        http: httpx.Client,
        get_secret: Callable[[str], str],
        breakers: BreakerRegistry | None = None,
    ) -> list[Sample]:
        base, headers, auth = resolve_url_and_auth(app, get_secret)

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            resp = http.get(f"{base}/", headers=headers, auth=auth)
            resp.raise_for_status()
            return [Sample({"sentinel_app": app.app}, 1.0, now, "pack_up")]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        return None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

    def group_members(
        self,
        app: AppFile,
        group: NodeGroup,
        http: httpx.Client,
        get_secret: Callable[[str], str],
    ) -> list[Member] | None:
        return None

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id=k, title=k.replace("_", " ").title(), promql=v)
            for k, v in SIGNALS.items()
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides([], app)
