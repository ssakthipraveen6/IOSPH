from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
import httpx

from sentinel.alerts.rules import AlertRule
from sentinel.collect.pollers.registry import BreakerRegistry
from sentinel.inventory.models import AppFile, NodeGroup
from sentinel.packs.base import (
    KeySignal,
    LicenceInfo,
    LogPattern,
    Member,
    PackCheck,
    apply_log_pattern_overrides,
    apply_signal_overrides,
    http_check,
    load_log_patterns_yaml,
    load_rules_yaml,
    register_pack,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.stores.metrics import Sample


def _parse_iso(ts: object) -> datetime | None:
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class ArgoWorkflowsPack:
    """Argo Workflows app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="running_workflows", title="Running workflows", promql=f'max(argoworkflows_running{{sentinel_app="{app.app}"}})', unit="workflows", warn=100, crit=250),
            KeySignal(id="failed_workflows", title="Failed workflows", promql=f'max(argoworkflows_failed{{sentinel_app="{app.app}"}})', unit="workflows", warn=5, crit=20),
            KeySignal(id="controller_queue_depth", title="Controller queue depth", promql=f'max(argo_workflows_queue_depth_count{{sentinel_app="{app.app}"}})', unit="items", warn=50, crit=200),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/api/v1/version", "No Argo Workflows URL configured")

    def poll(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str], breakers: BreakerRegistry | None = None) -> list[Sample]:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        comp = next((c for c in app.components if c.kind == "url" and c.enabled and c.hosts), None)
        namespace = (comp.labels.get("namespace") if comp else None) or "argo"
        fields = "items.metadata.name,items.status.phase,items.status.startedAt,items.status.finishedAt"

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            cutoff_1h = now - timedelta(hours=1)
            resp = http.get(
                f"{base}/api/v1/workflows/{namespace}",
                params={"fields": fields},
                headers=headers,
                auth=auth,
            )
            resp.raise_for_status()
            items = resp.json().get("items") or []
            running = 0
            pending = 0
            failed = 0
            failed_1h = 0
            oldest_running_s = 0.0
            for w in items:
                st = w.get("status") or {}
                phase = st.get("phase")
                if phase == "Running":
                    running += 1
                    started = _parse_iso(st.get("startedAt"))
                    if started:
                        oldest_running_s = max(oldest_running_s, (now - started).total_seconds())
                elif phase == "Pending":
                    pending += 1
                elif phase in ("Failed", "Error"):
                    failed += 1
                    finished = _parse_iso(st.get("finishedAt"))
                    if finished and finished >= cutoff_1h:
                        failed_1h += 1
            return [
                Sample({"sentinel_app": app.app}, 1.0, now, "pack_up"),
                Sample({"sentinel_app": app.app}, float(running), now, "argoworkflows_running"),
                Sample({"sentinel_app": app.app}, float(pending), now, "argoworkflows_pending"),
                Sample({"sentinel_app": app.app}, float(failed), now, "argoworkflows_failed"),
                Sample({"sentinel_app": app.app}, float(failed_1h), now, "argoworkflows_failed_1h"),
                Sample({"sentinel_app": app.app}, oldest_running_s, now, "argoworkflows_oldest_running_seconds"),
            ]

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/v1/version", headers=headers, auth=auth)
        if resp.status_code != 200:
            return None
        ver = resp.json().get("version")
        return {"argoworkflows": str(ver)} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

    def group_members(self, app: AppFile, group: NodeGroup, http: httpx.Client, get_secret: Callable[[str], str]) -> list[Member] | None:
        return None


register_pack("argoworkflows", ArgoWorkflowsPack())
