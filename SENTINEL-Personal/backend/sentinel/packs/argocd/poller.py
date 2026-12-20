from collections.abc import Callable
from datetime import datetime, timezone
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


class ArgoCdPack:
    """Argo CD app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="apps_out_of_sync", title="Apps out of sync", promql=f'max(argocd_apps_out_of_sync{{sentinel_app="{app.app}"}})', unit="apps", warn=5, crit=15),
            KeySignal(id="apps_degraded", title="Apps degraded", promql=f'max(argocd_apps_degraded{{sentinel_app="{app.app}"}})', unit="apps", warn=1, crit=3),
            KeySignal(id="repo_server_latency", title="Repo-server latency", promql=f'avg(argocd_repo_server_request_duration_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=2000, crit=5000),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/api/version", "No Argo CD URL configured")

    def poll(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str], breakers: BreakerRegistry | None = None) -> list[Sample]:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        stuck_s = 30 * 60.0

        def _do() -> list[Sample]:
            now = datetime.now(timezone.utc)
            resp = http.get(f"{base}/api/v1/applications", headers=headers, auth=auth)
            resp.raise_for_status()
            items = resp.json().get("items", [])
            out_of_sync = sum(1 for a in items if (a.get("status") or {}).get("sync", {}).get("status") == "OutOfSync")
            degraded = sum(1 for a in items if (a.get("status") or {}).get("health", {}).get("status") == "Degraded")
            missing = sum(1 for a in items if (a.get("status") or {}).get("health", {}).get("status") == "Missing")
            sync_failed = sum(
                1
                for a in items
                if (a.get("status") or {}).get("operationState", {}).get("phase") in ("Failed", "Error")
            )
            progressing_stuck = 0
            for a in items:
                st = a.get("status") or {}
                if st.get("health", {}).get("status") == "Progressing":
                    started = _parse_iso((st.get("operationState") or {}).get("startedAt"))
                    if started and (now - started).total_seconds() >= stuck_s:
                        progressing_stuck += 1

            out = [
                Sample({"sentinel_app": app.app}, 1.0, now, "pack_up"),
                Sample({"sentinel_app": app.app}, float(out_of_sync), now, "argocd_apps_out_of_sync"),
                Sample({"sentinel_app": app.app}, float(degraded), now, "argocd_apps_degraded"),
                Sample({"sentinel_app": app.app}, float(missing), now, "argocd_apps_missing"),
                Sample({"sentinel_app": app.app}, float(sync_failed), now, "argocd_sync_failed"),
                Sample({"sentinel_app": app.app}, float(progressing_stuck), now, "argocd_apps_progressing_stuck"),
            ]
            try:
                c_resp = http.get(f"{base}/api/v1/clusters", headers=headers, auth=auth)
                if c_resp.status_code == 200:
                    for cl in c_resp.json().get("items") or []:
                        cname = str(cl.get("name") or cl.get("server") or "unknown")
                        conn_status = str(((cl.get("connectionState") or {}).get("status") or "")).lower()
                        ok = 1.0 if conn_status == "successful" else 0.0
                        out.append(Sample({"sentinel_app": app.app, "cluster": cname}, ok, now, "argocd_cluster_connected"))
            except (httpx.HTTPError, ValueError):
                pass
            return out

        return safe_poll(app, base, _do, breakers=breakers)

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def counts(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int] | None:
        """Number of Argo CD projects."""
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/v1/projects", headers=headers, auth=auth)
        resp.raise_for_status()
        return {"projects": len(resp.json().get("items") or [])}

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/api/version", headers=headers, auth=auth)
        if resp.status_code != 200:
            return None
        ver = resp.json().get("Version")
        return {"argocd": str(ver)} if ver else None

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        return None

    def group_members(self, app: AppFile, group: NodeGroup, http: httpx.Client, get_secret: Callable[[str], str]) -> list[Member] | None:
        return None


register_pack("argocd", ArgoCdPack())
