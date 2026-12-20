from collections.abc import Callable
import re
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
    resolve_targets,
    resolve_url_and_auth,
    safe_poll,
)
from sentinel.packs.artifactory.geo import replication_lag
from sentinel.stores.metrics import Sample
from sentinel.timeutil import parse_date_lenient

# Replicated repositories checked per poll; each is one API call.
MAX_REPLICATED_REPOS = 25


def _used_pct(storageinfo: dict) -> float:
    """Percent used from /api/storageinfo. Artifactory writes usedSpace as "46 TB (92.0%)"."""
    used = str((storageinfo.get("fileStoreSummary") or {}).get("usedSpace", ""))
    m = re.search(r"([\d.]+)\s*%", used)
    if m:
        return float(m.group(1))
    try:
        return float(storageinfo.get("storage_used_pct", 0.0))
    except (TypeError, ValueError):
        return 0.0


class ArtifactoryPack:
    """JFrog Artifactory app pack."""

    def signals(self, app: AppFile) -> dict[str, str]:
        return {s.id: s.promql for s in self.key_signals(app)}

    def key_signals(self, app: AppFile) -> list[KeySignal]:
        base = [
            KeySignal(id="download_latency", title="Download latency", promql=f'avg(artifactory_download_duration_ms{{sentinel_app="{app.app}"}})', unit="ms", warn=1000, crit=3000),
            KeySignal(id="request_error_rate", title="Request error rate", promql=f'avg(artifactory_http_5xx_rate{{sentinel_app="{app.app}"}}) * 100', unit="%", warn=1, crit=5),
            KeySignal(id="storage_used_pct", title="Storage used %", promql=f'max(artifactory_storage_used_pct{{sentinel_app="{app.app}"}})', unit="%", warn=80, crit=90),
            KeySignal(id="xray_scan_queue", title="Xray scan queue", promql=f'max(xray_scan_queue_length{{sentinel_app="{app.app}"}})', unit="items", warn=500, crit=2000),
            KeySignal(id="replication_lag", title="Replication lag", promql=f'max(artifactory_replication_lag_seconds{{sentinel_app="{app.app}"}})', unit="s", warn=300, crit=900),
        ]
        return apply_signal_overrides(base, app)

    def log_patterns(self, app: AppFile) -> list[LogPattern]:
        return apply_log_pattern_overrides(load_log_patterns_yaml(Path(__file__).parent / "logpatterns.yaml"), app)

    def healthcheck(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> PackCheck:
        return http_check(app, http, get_secret, "/artifactory/api/system/ping", "No Artifactory URL configured", body_contains="OK")

    def poll(
        self,
        app: AppFile,
        http: httpx.Client,
        get_secret: Callable[[str], str],
        breakers: BreakerRegistry | None = None,
    ) -> list[Sample]:
        targets = resolve_targets(app, get_secret)
        if not targets:
            return []
        all_samples: list[Sample] = []
        for t in targets:
            if t.role == "xray":
                def _do_xray(target=t) -> list[Sample]:
                    now = datetime.now(timezone.utc)
                    r = http.get(f"{target.url}/xray/api/v1/system/ping", headers=target.headers, auth=target.auth)
                    up = 1.0 if r.status_code == 200 else 0.0
                    lab = {"sentinel_app": app.app, "site": target.instance or target.id}
                    if target.region:
                        lab["region"] = target.region
                    return [Sample(lab, up, now, "xray_up")]

                all_samples.extend(safe_poll(app, t.url, _do_xray, breakers=breakers, target=t))
                continue

            def _do(target=t) -> list[Sample]:
                now = datetime.now(timezone.utc)
                resp = http.get(f"{target.url}/artifactory/api/storageinfo", headers=target.headers, auth=target.auth)
                resp.raise_for_status()
                data = resp.json()
                summary = data.get("binariesSummary") or {}
                fs_summary = data.get("fileStoreSummary") or {}
                storage_type = str(fs_summary.get("storageType") or "unknown")
                raw_count = str(summary.get("binariesCount", "0")).replace(",", "").strip()
                try:
                    bin_count = float(raw_count)
                except ValueError:
                    bin_count = 0.0
                labels = {"sentinel_app": app.app}
                out = [
                    Sample(dict(labels), 1.0, now, "pack_up"),
                    Sample({**labels, "storage_type": storage_type}, 1.0, now, "artifactory_binarystore_type"),
                    Sample(dict(labels), bin_count, now, "artifactory_binaries_count"),
                ]
                if "s3" not in storage_type.lower():
                    out.append(Sample(dict(labels), _used_pct(data), now, "artifactory_storage_used_pct"))
                out.extend(self._replication_samples(target.url, target.headers, target.auth, http, labels, now))
                return out

            all_samples.extend(safe_poll(app, t.url, _do, breakers=breakers, target=t))
        return all_samples

    def _replication_samples(self, base, headers, auth, http: httpx.Client, labels: dict, now: datetime) -> list[Sample]:
        """Lag per replicated repository and target site. Replication problems never fail the main poll."""
        try:
            resp = http.get(f"{base}/artifactory/api/replications", headers=headers, auth=auth)
            if resp.status_code != 200:
                return []
            repos = sorted({str(r.get("repoKey")) for r in resp.json() if r.get("repoKey") and r.get("enabled", True)})
        except (httpx.HTTPError, ValueError, AttributeError):
            return []
        samples: list[Sample] = []
        for repo in repos[:MAX_REPLICATED_REPOS]:
            try:
                r = http.get(f"{base}/artifactory/api/replication/{repo}", headers=headers, auth=auth)
                if r.status_code != 200:
                    continue
                targets = replication_lag(r.json(), now)
            except (httpx.HTTPError, ValueError, AttributeError):
                continue
            for t in targets:
                lab = {**labels, "repo": repo, "site": t["site"]}
                if t["lag_seconds"] is not None:
                    samples.append(Sample(dict(lab), t["lag_seconds"], now, "artifactory_replication_lag_seconds"))
                samples.append(Sample(dict(lab), 1.0 if t["status"].lower() == "ok" else 0.0, now, "artifactory_replication_ok"))
        return samples

    def default_rules(self) -> list[AlertRule]:
        return load_rules_yaml(Path(__file__).parent / "rules.yaml")

    def version(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, str] | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/artifactory/api/system/version", headers=headers, auth=auth)
        resp.raise_for_status()
        ver = resp.json().get("version")
        return {"artifactory": str(ver)} if ver else None

    def counts(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> dict[str, int] | None:
        """Number of repositories (local, remote, virtual and federated together)."""
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/artifactory/api/repositories", headers=headers, auth=auth)
        resp.raise_for_status()
        repos = resp.json()
        return {"repositories": len(repos) if isinstance(repos, list) else 0}

    def licence(self, app: AppFile, http: httpx.Client, get_secret: Callable[[str], str]) -> LicenceInfo | None:
        base, headers, auth = resolve_url_and_auth(app, get_secret)
        if not base:
            return None
        resp = http.get(f"{base}/artifactory/api/system/license", headers=headers, auth=auth)
        resp.raise_for_status()
        valid_through = resp.json().get("validThrough")
        expires_at = None
        days_left = 0
        if valid_through:
            # Artifactory sends a written-out date ("Jun 18, 2027"), not ISO-8601.
            expires_at = parse_date_lenient(valid_through)
            if expires_at is not None:
                days_left = max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds() // 86400))
        return LicenceInfo(product="JFrog Artifactory", days_left=days_left, expires_at=expires_at, source="api")

    def group_members(
        self,
        app: AppFile,
        group: NodeGroup,
        http: httpx.Client,
        get_secret: Callable[[str], str],
    ) -> list[Member] | None:
        targets = resolve_targets(app, get_secret)
        is_xray = "xray" in group.role.lower() or "xray" in group.id.lower()
        if is_xray:
            pool = [t for t in targets if t.role == "xray"]
            if group.region:
                chosen = next((t for t in pool if t.region == group.region), None)
            else:
                chosen = pool[0] if pool else None
            if chosen is None:
                return None
            resp = http.get(f"{chosen.url}/xray/api/v1/system/ping", headers=chosen.headers, auth=chosen.auth)
            return [Member(name=chosen.instance or chosen.id, state="online" if resp.status_code == 200 else "offline")]

        art_targets = [t for t in targets if t.role != "xray"]
        chosen = None
        if group.parent:
            chosen = next((t for t in art_targets if t.id == group.parent or t.instance == group.parent), None)
        if chosen is None and group.region:
            chosen = next((t for t in art_targets if t.region == group.region), None)
        if chosen is None and not group.region and art_targets:
            chosen = art_targets[0]
        if chosen is None:
            return None
        resp = http.get(f"{chosen.url}/artifactory/api/v1/system/nodes", headers=chosen.headers, auth=chosen.auth)
        resp.raise_for_status()
        return [
            Member(
                name=str(n.get("node_id") or n.get("name", "node")),
                state="online" if str(n.get("state", "RUNNING")).upper() in ("RUNNING", "HEALTHY", "ONLINE") else "offline",
            )
            for n in resp.json().get("nodes", [])
        ]


register_pack("artifactory", ArtifactoryPack())
