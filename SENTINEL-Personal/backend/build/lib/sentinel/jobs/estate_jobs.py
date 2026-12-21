"""Estate jobs: node groups, agent fleet, host file changes, CVE scan, directory and gateway config."""
import logging

from sentinel.packs.base import pack_for
from sentinel.secrets import get_secret
from sentinel.stores.metrics import Sample
from sentinel.worker import JobContext

from sentinel.jobs.common import _ctx_switches, _mark_not_configured, _tag_comp  # noqa: F401

logger = logging.getLogger(__name__)


def _groups(ctx: JobContext) -> None:
    """Discover node group members and write expected vs discovered counts."""
    from sentinel.connectors.k8s import k8s_group_members
    from sentinel.packs.base import Member

    sw = _ctx_switches(ctx)
    samples: list[Sample] = []
    jenkins_scans: dict[str, object] = {}  # one full agent read per app per run, shared by its groups
    with ctx.make_http() as http:
        for app_id, app in ctx.inventory_store.current.apps.items():
            if not app.enabled or not sw.is_on("app", app_id) or not app.node_groups:
                continue
            pack = pack_for(app.pack or app_id)
            from sentinel.setup_check import all_placeholders, app_not_set_up

            app_example = app_not_set_up(app, ctx.settings)
            for group in app.node_groups:
                if not group.enabled or not sw.is_on("group", f"{app_id}/{group.id}"):
                    continue
                if group.discovery == "none":
                    continue
                if not ctx.settings.alert_on_placeholder_endpoints and (
                    (app_example and group.discovery == "pack")
                    or (group.discovery == "hosts" and all_placeholders(group.hosts))
                ):
                    # Example URLs or example host names: no "0 of N online" alerts before the
                    # real values are filled in. Readiness shows the group as not configured.
                    samples.append(Sample(
                        labels={"sentinel_app": app_id, "group": group.id, "state": "not_configured"},
                        value=1.0, at=ctx.now, name="sentinel_group_state",
                    ))
                    continue
                try:
                    members: list[Member] | None = None
                    if group.discovery == "pack":
                        from sentinel.packs.endpoints import group_members as _members

                        jenkins_agents = (app.pack or app_id) == "jenkins" and group.role == "build_agent" \
                            and group.id not in app.endpoints.members
                        if jenkins_agents:
                            from sentinel.packs.jenkins.agents import (
                                AgentScan, agent_map_samples, file_rows_from_metrics, refresh_scan)

                            scan = jenkins_scans.get(app_id)
                            if scan is None:
                                scan = jenkins_scans[app_id] = refresh_scan(app, http, get_secret, ctx.settings)
                        members = _members(pack, app, group, http, get_secret)
                        if jenkins_agents and members is not None:
                            hosts = list(group.hosts) or [m.name for m in members]
                            names = {m.name for m in members}
                            group_scan = AgentScan(
                                agents=[a for a in scan.agents if a["agent"] in names],
                                controller_urls=scan.controller_urls, errors=scan.errors)
                            samples.extend(agent_map_samples(
                                app_id, group.id, hosts, group_scan, file_rows_from_metrics(ctx.metrics, app_id), ctx.now))
                    elif group.discovery == "k8s":
                        members = k8s_group_members(group, ctx.metrics)
                    elif group.discovery == "hosts" and ctx.metrics is not None:
                        from sentinel.health.host_pct import one_host_up_query

                        members = []
                        for h in group.hosts:
                            s = ctx.metrics.instant(one_host_up_query(h))
                            members.append(Member(name=h, state="online" if s and s[0].value >= 1.0 else "offline"))
                except Exception as exc:
                    logger.warning("Group discovery %s/%s failed: %s", app_id, group.id, exc)
                    samples.append(
                        Sample(
                            labels={"sentinel_app": app_id, "group": group.id, "state": "error"},
                            value=1.0,
                            at=ctx.now,
                            name="sentinel_group_state",
                            reason=str(exc),
                        )
                    )
                    continue

                if members is None:
                    samples.append(
                        Sample(
                            labels={"sentinel_app": app_id, "group": group.id, "state": "not_configured"},
                            value=1.0,
                            at=ctx.now,
                            name="sentinel_group_state",
                        )
                    )
                    continue

                counts = {"online": 0, "offline": 0, "busy": 0, "idle": 0}
                for m in members:
                    counts[m.state] = counts.get(m.state, 0) + 1
                for st_name, cnt in counts.items():
                    samples.append(
                        Sample(
                            labels={"sentinel_app": app_id, "group": group.id, "state": st_name},
                            value=float(cnt),
                            at=ctx.now,
                            name="sentinel_group_members",
                        )
                    )
                samples.append(
                    Sample(
                        labels={"sentinel_app": app_id, "group": group.id},
                        value=float(group.expected_count),
                        at=ctx.now,
                        name="sentinel_group_expected",
                    )
                )
    if samples:
        ctx.writer.write(samples)

def _fleet(ctx: JobContext) -> None:
    """Compute agent fleet health and persist to agents table."""
    from sentinel.fleet import compute_fleet_states, load_pinned_agent_version, upsert_fleet_rows

    sw = _ctx_switches(ctx)
    rows = compute_fleet_states(
        ctx.inventory_store.current,
        ctx.metrics,
        ctx.now,
        switches=sw,
        pinned_agent_version=load_pinned_agent_version(),
    )
    if ctx.engine is not None:
        from sqlalchemy.orm import Session

        with Session(ctx.engine) as s:
            upsert_fleet_rows(s, rows, ctx.now)

    # Emit fleet summary metrics
    by_state: dict[str, int] = {}
    for r in rows:
        by_state[r.state] = by_state.get(r.state, 0) + 1
    samples = [
        Sample(labels={"state": st}, value=float(cnt), at=ctx.now, name="sentinel_fleet_hosts")
        for st, cnt in by_state.items()
    ]
    if samples:
        ctx.writer.write(samples)

def _host_changes(ctx: JobContext) -> None:
    """Ingest file_changed events from otel_logs into host_changes."""
    if ctx.log_store is None or ctx.engine is None:
        return
    from sqlalchemy.orm import Session
    from sentinel.changes_store import ingest_host_changes

    with Session(ctx.engine) as s:
        ingest_host_changes(ctx.log_store, s, ctx.now)

def _cve_scan(ctx: JobContext) -> None:
    """Scan host SBOMs with Trivy offline and update cve_findings."""
    if ctx.engine is None:
        return
    from sqlalchemy.orm import Session
    from sentinel.security.scan import scan_sbom_file, sync_host_findings

    sbom_dir = ctx.settings.data_dir / "sbom"
    if not sbom_dir.is_dir():
        return
    sw = _ctx_switches(ctx)
    host_to_app: dict[str, str] = {}
    for app_id, app in ctx.inventory_store.current.apps.items():
        if not app.enabled or not sw.is_on("app", app_id):
            continue
        for c in app.components:
            for h in c.hosts:
                host_to_app[h] = app_id

    cache_dir = ctx.settings.data_dir / "trivy-db"
    with Session(ctx.engine) as s:
        for sbom_path in sorted(sbom_dir.glob("*.json")):
            host = sbom_path.stem
            app_id = host_to_app.get(host)
            if not app_id:
                continue
            try:
                findings = scan_sbom_file(sbom_path, cache_dir=cache_dir if cache_dir.is_dir() else None)
                sync_host_findings(s, host, app_id, findings, ctx.now)
            except Exception as exc:
                logger.warning("CVE scan failed for %s: %s", host, exc)

def _shared_not_ready(labels: dict[str, str], state: str, why: str, now) -> Sample:
    """The check could not run. This is reported apart from up/down, so no outage alert fires."""
    return Sample(labels={**labels, "state": state}, value=1.0, at=now, name="sentinel_shared_check_not_ready", reason=why)

def _poll_directory(ctx: JobContext) -> None:
    """Check each shared LDAP and SSO item on its own host."""
    from sentinel.collect.pollers.directory import check_ldap, check_oidc_token, check_sso
    from sentinel.setup_check import is_placeholder

    sw = _ctx_switches(ctx)
    samples: list[Sample] = []
    http = None
    for sid, item in sorted(ctx.inventory_store.current.shared.items()):
        if not item.enabled or not sw.is_on("shared", sid):
            continue
        labels = {"shared_id": sid}
        if item.kind == "ldap":
            if is_placeholder(item.host) and not ctx.settings.alert_on_placeholder_endpoints:
                samples.append(_shared_not_ready(labels, "not_configured", "host in shared.yaml is still the example value", ctx.now))
                continue
            if not item.host or not (item.bind_dn or ctx.settings.ldap_bind_dn):
                samples.append(_shared_not_ready(labels, "not_configured", "host and bind_dn are not set in shared.yaml", ctx.now))
                continue
            try:
                pw = get_secret(item.secret or ctx.settings.ldap_bind_password_secret)
            except Exception as exc:
                samples.append(_shared_not_ready(labels, "secret_unavailable", f"secret not available: {type(exc).__name__}", ctx.now))
                continue
            port = item.port or (636 if item.use_ssl else 389)
            samples.extend(check_ldap(item, item.host, port, item.bind_dn or ctx.settings.ldap_bind_dn, pw,
                                      item.base_dn or ctx.settings.ldap_base_dn, ctx.now, use_ssl=item.use_ssl))
        elif item.kind == "sso":
            if not item.metadata_url or (is_placeholder(item.metadata_url) and not ctx.settings.alert_on_placeholder_endpoints):
                samples.append(_shared_not_ready(labels, "not_configured", "metadata_url in shared.yaml is not set or still the example value", ctx.now))
                continue
            http = http or ctx.make_http()
            samples.extend(check_sso(item, item.metadata_url, http, ctx.now))
            if item.oidc_token_url and item.oidc_client_id:
                try:
                    secret = get_secret(item.secret or f"{sid}-oidc-client-secret")
                except Exception as exc:
                    samples.append(_shared_not_ready(labels, "secret_unavailable", f"OIDC client secret not available: {type(exc).__name__}", ctx.now))
                    continue
                samples.extend(check_oidc_token(item, item.oidc_token_url, item.oidc_client_id, secret, http, ctx.now))
    if samples:
        ctx.writer.write(samples)

def _gateway_config(ctx: JobContext) -> None:
    """Re-render this VM's gateway config when the inventory or switches change."""
    import socket

    from sentinel.collect.gateway_apply import apply_gateway_config

    result = apply_gateway_config(ctx.inventory_store.current, ctx.settings, _ctx_switches(ctx))
    if result.state == "not_installed":
        return
    prev = ctx.state.get("gateway_config_state")
    ctx.state["gateway_config_state"] = (result.state, result.config_hash)
    if result.state != "unchanged" and ctx.engine is not None:
        from sqlalchemy.orm import Session

        from sentinel.audit import record

        with Session(ctx.engine) as s:
            record(s, "worker", "gateway.config", socket.gethostname(),
                   {"state": result.state, "hash": result.config_hash, "detail": result.detail[:500]})
    if prev != ctx.state["gateway_config_state"]:
        ctx.writer.write([
            Sample(
                labels={"host_name": socket.gethostname(), "state": result.state, "config_hash": result.config_hash},
                value=0.0 if result.state in ("invalid", "restart_failed") else 1.0,
                at=ctx.now,
                name="sentinel_gateway_config_ok",
            )
        ])
