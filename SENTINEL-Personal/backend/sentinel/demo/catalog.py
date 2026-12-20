"""Deterministic sample-data metric catalog for the stg_demo environment."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import random
import zlib

from sentinel.stores.metrics import Sample

DEMO_ENV = "stg_demo"

# Editable sample values: hosts listed here show these CPU / memory / disk numbers in DEMO.
DEMO_VALUES_FILE = Path(__file__).resolve().parents[3] / "fixtures" / "demo" / "sample-metrics-snapshot.json"


@lru_cache(maxsize=1)
def _pinned_hosts() -> dict[str, dict]:
    """host -> {cpu_pct, mem_pct, disk_pct} from demo/sample-metrics-snapshot.json (empty if the file is absent)."""
    try:
        data = json.loads(DEMO_VALUES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {h["host"]: h for h in data.get("hosts", []) if isinstance(h, dict) and h.get("host")}


def _pinned(host: str, key: str, r: random.Random) -> float | None:
    """The file's value as a 0-1 ratio with a little noise, so graphs still move."""
    v = _pinned_hosts().get(host, {}).get(key)
    return None if v is None else min(0.99, max(0.0, float(v) / 100.0 + r.uniform(-0.01, 0.01)))

# Per-component story overrides so validation screens show realistic warnings & failures.
STORY = {
    "critical_components": {"demo-jenkins/controller-2", "demo-sonarqube/url"},
    "warning_components": {"demo-artifactory/db", "demo-artifactory/nas", "demo-jenkins/vip"},
    "no_data_components": {"demo-imagebuilder/spare"},
    "high_cpu_host": "demo-ib-wrk-01",
    "timeout_url": "demo-sonarqube/url",
    "avi_degraded_vs": "demo-jenkins/vip",
    "nas_high_comp": "demo-artifactory/nas",
    "disk_full_host": "demo-art-db-01",
    "disk_full_comp": "demo-artifactory/db",
    "group_online": {
        ("demo-jenkins", "win-build"): 16,    # 80% -> below 90% warn
        ("demo-jenkins", "linux-build"): 12,  # 60% -> below 75% crit
        ("demo-teamcity", "agents"): 10,      # 100% -> healthy
    },
}


def _rng(metric: str, item_id: str, t: datetime) -> random.Random:
    minute = int(t.timestamp()) // 60
    seed = zlib.crc32(f"{metric}:{item_id}:{minute}".encode("utf-8"))
    return random.Random(seed)


def _diurnal(t: datetime, base: float, amp: float, noise: float, r: random.Random) -> float:
    hour = (t.timestamp() % 86400) / 3600.0
    wave = math.sin((hour - 6.0) * math.pi / 12.0) * amp
    return round(max(0.0, base + wave + r.uniform(-noise, noise)), 2)


def _sample(name: str, value: float, t: datetime, **labels: str) -> Sample:
    lbls = {k: v for k, v in labels.items() if v}
    lbls["sentinel_env"] = DEMO_ENV
    return Sample(name=name, labels=lbls, value=float(value), at=t.astimezone(timezone.utc))


Generator = Callable[[dict, datetime], list[Sample]]


def _simple_comp(
    metric: str,
    kinds: tuple[str, ...],
    base: float,
    amp: float = 5.0,
    noise: float = 2.0,
    pack_filter: str | None = None,
) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        for cid, comp in ctx["components"]:
            if comp.kind not in kinds or cid in STORY["no_data_components"]:
                continue
            app_id = cid.split("/", 1)[0]
            app_obj = ctx["apps"].get(app_id)
            if pack_filter and getattr(app_obj, "pack", None) != pack_filter:
                continue
            r = _rng(metric, cid, t)
            val = _diurnal(t, base, amp, noise, r)
            out.append(_sample(metric, val, t, sentinel_component=cid, sentinel_app=app_id))
        return out

    return gen


def _simple_app(metric: str, pack_filter: str | None, base: float, amp: float = 4.0, noise: float = 1.5) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        for app_id, app in ctx["apps"].items():
            if not app.enabled:
                continue
            if pack_filter and app.pack != pack_filter:
                continue
            r = _rng(metric, app_id, t)
            out.append(_sample(metric, _diurnal(t, base, amp, noise, r), t, sentinel_app=app_id))
        return out

    return gen


def _host_up(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    for h, app_id, cid in ctx["hosts"]:
        if cid in STORY["no_data_components"]:
            continue
        down = cid == "demo-jenkins/controller-2"
        out.append(_sample("up", 0.0 if down else 1.0, t, host_name=h, sentinel_app=app_id, sentinel_component=cid, agent_version="0.114.0", os=ctx["host_os"].get(h, "linux")))
    return out


def _cpu_util(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    for h, app_id, cid in ctx["hosts"]:
        if cid in STORY["no_data_components"]:
            continue
        r = _rng("cpu", h, t)
        busy = 0.95 if h == STORY["high_cpu_host"] else _diurnal(t, 0.28, 0.12, 0.05, r)
        busy = min(0.98, max(0.05, busy))
        busy = _pinned(h, "cpu_pct", r) or busy
        out.append(_sample("system_cpu_utilization_ratio", round(busy, 3), t, host_name=h, cpu="cpu0", state="user", sentinel_app=app_id))
        out.append(_sample("system_cpu_utilization_ratio", round(1.0 - busy, 3), t, host_name=h, cpu="cpu0", state="idle", sentinel_app=app_id))
    return out


def _cpu_time(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    base_sec = t.timestamp()
    for h, app_id, cid in ctx["hosts"]:
        if cid in STORY["no_data_components"]:
            continue
        idle_rate = 0.05 if h == STORY["high_cpu_host"] else 0.72
        out.append(_sample("system_cpu_time_seconds_total", round(base_sec * idle_rate, 2), t, host_name=h, cpu="cpu0", state="idle", sentinel_app=app_id))
    return out


def _mem_util(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    for h, app_id, cid in ctx["hosts"]:
        if cid in STORY["no_data_components"]:
            continue
        r = _rng("mem", h, t)
        used = min(0.95, _diurnal(t, 0.58, 0.06, 0.03, r))
        used = _pinned(h, "mem_pct", r) or used
        out.append(_sample("system_memory_utilization_ratio", round(used, 3), t, host_name=h, state="used", sentinel_app=app_id))
    return out


def _fs_util(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    now_ts = ctx["now"].timestamp()
    days_ago = max(0.0, (now_ts - t.timestamp()) / 86400.0)
    for h, app_id, cid in ctx["hosts"]:
        if cid in STORY["no_data_components"]:
            continue
        r = _rng("fs", h, t)
        if h == STORY["disk_full_host"]:
            # Rising ~1.5%/day to 91% today -> capacity forecast ~6 days.
            used = max(0.45, min(0.95, 0.91 - days_ago * 0.015))
        else:
            used = min(0.85, _diurnal(t, 0.48, 0.02, 0.01, r))
            used = _pinned(h, "disk_pct", r) or used  # the filling-disk story keeps its trend
        out.append(_sample("system_filesystem_utilization_ratio", round(used, 3), t, host_name=h, mount="/", sentinel_app=app_id))
    return out


def _capacity_pct(metric: str, base: float) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        now_ts = ctx["now"].timestamp()
        days_ago = max(0.0, (now_ts - t.timestamp()) / 86400.0)
        for h, app_id, cid in ctx["hosts"]:
            if cid in STORY["no_data_components"]:
                continue
            r = _rng(metric, h, t)
            if metric == "disk_used_pct" and h == STORY["disk_full_host"]:
                val = max(45.0, min(95.0, 91.0 - days_ago * 1.5))
            elif metric == "cpu_used_pct" and h == STORY["high_cpu_host"]:
                val = 95.0
            else:
                val = min(88.0, _diurnal(t, base, 4.0, 1.5, r))
            out.append(_sample(metric, round(val, 2), t, host=h, mount="/" if metric == "disk_used_pct" else "", sentinel_app=app_id))
        return out

    return gen


def _avi_samples(metric: str) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        for cid, comp in ctx["components"]:
            if comp.kind != "avi_vs":
                continue
            app_id = cid.split("/", 1)[0]
            if metric == "avi_vs_up":
                val = 1.0
            elif metric in ("avi_pool_members_up", "avi_pool_member_up"):
                val = 2.0 if cid == STORY["avi_degraded_vs"] else 3.0
            elif metric == "avi_pool_members_total":
                val = 3.0
            else:
                val = _diurnal(t, 28.0, 8.0, 3.0, _rng(metric, cid, t))
            out.append(_sample(metric, val, t, sentinel_component=cid, sentinel_app=app_id))
        return out

    return gen


def _nas_samples(metric: str) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        for cid, comp in ctx["components"]:
            if comp.kind != "nas_share":
                continue
            app_id = cid.split("/", 1)[0]
            high = cid == STORY["nas_high_comp"]
            if metric == "nas_share_up":
                val = 1.0
            elif metric == "nas_used_pct":
                val = 87.0 if high else _diurnal(t, 52.0, 2.0, 0.5, _rng(metric, cid, t))
            elif metric == "nas_used_bytes":
                val = (870 if high else 520) * 1024 * 1024 * 1024
            else:
                val = 42.0 if high else _diurnal(t, 4.5, 1.0, 0.5, _rng(metric, cid, t))
            out.append(_sample(metric, val, t, sentinel_component=cid, sentinel_app=app_id, op="write"))
        return out

    return gen


# Days left of the demo URL certificates (picked per component, stable across runs).
_DEMO_CERT_DAYS = (6, 21, 48, 75, 120, 190, 260, 340)


def _url_samples(metric: str) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        for cid, comp in ctx["components"]:
            if comp.kind != "url":
                continue
            app_id = cid.split("/", 1)[0]
            is_timeout = cid == STORY["timeout_url"]
            if metric == "url_up":
                val = 0.0 if is_timeout else 1.0
                out.append(_sample(metric, val, t, sentinel_component=cid, sentinel_app=app_id))
            elif metric in ("url_response_ms", "url_duration_ms"):
                val = 5000.0 if is_timeout else _diurnal(t, 85.0, 15.0, 5.0, _rng(metric, cid, t))
                out.append(_sample(metric, val, t, sentinel_component=cid, sentinel_app=app_id))
            elif metric == "url_up_reason" and is_timeout:
                out.append(_sample(metric, 1.0, t, sentinel_component=cid, sentinel_app=app_id, reason="timeout"))
            elif metric == "url_cert_days_left" and comp.hosts and str(comp.hosts[0]).startswith("https://"):
                # Same labels as the real URL check (url, subject, fingerprint); spread of days so
                # Certificates & licences shows expired-soon, warning and healthy rows.
                url = str(comp.hosts[0])
                host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
                days = float(_DEMO_CERT_DAYS[zlib.crc32(cid.encode("utf-8")) % len(_DEMO_CERT_DAYS)])
                fp = f"{zlib.crc32(url.encode('utf-8')):08x}" * 5
                out.append(_sample(metric, days, t, sentinel_component=cid, sentinel_app=app_id, url=url,
                                   subject=host, fingerprint=fp, sig_alg="sha256WithRSAEncryption"))
        return out

    return gen


def _k8s_samples(metric: str) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        out: list[Sample] = []
        clusters = [cid for cid, comp in ctx["components"] if comp.kind == "k8s_cluster"] + [
            sid for sid, item in ctx["shared"].items() if item.kind == "k8s_cluster"
        ]
        for cl in clusters:
            if metric == "kube_node_status_condition":
                for node in (f"{cl}-node-1", f"{cl}-node-2"):
                    out.append(_sample(metric, 1.0, t, cluster=cl, node=node, condition="Ready"))
            elif metric == "kube_pod_status_phase":
                for ns in ("demo-jenkins", "demo-artifactory"):
                    out.append(_sample(metric, 1.0, t, cluster=cl, namespace=ns, phase="Running", pod=f"{ns}-web-0", workload=f"{ns}-web"))
                    out.append(_sample(metric, 1.0, t, cluster=cl, namespace=ns, phase="Pending", pod=f"{ns}-job-1", workload=f"{ns}-job"))
            elif metric == "k8s_volume_used_ratio":
                out.append(_sample(metric, 0.64, t, cluster=cl, namespace="demo-artifactory", persistentvolumeclaim="art-data-pvc"))
            elif metric == "kube_pod_container_status_restarts_total":
                out.append(_sample(metric, 2.0, t, cluster=cl, namespace="demo-jenkins", pod="demo-jenkins-web-0"))
        return out

    return gen


def _job_samples(metric: str) -> Generator:
    def gen(ctx: dict, t: datetime) -> list[Sample]:
        ts = t.timestamp()
        out: list[Sample] = []
        for j in ("poll_avi", "check_urls", "poll_nas", "poll_packs", "evaluate_status", "demo_feed"):
            if metric == "sentinel_job_last_run_seconds":
                val = ts - 15.0
            elif metric == "sentinel_job_duration_seconds":
                val = 1.2
            else:
                val = 0.0
            out.append(_sample(metric, val, t, job=j))
        return out

    return gen


def _component_status(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    for cid, comp in ctx["components"]:
        if cid in STORY["no_data_components"] or not comp.enabled:
            continue
        app_id = cid.split("/", 1)[0]
        if not ctx["apps"][app_id].enabled:
            continue
        code = 0.0
        if cid in STORY["critical_components"]:
            code = 2.0
        elif cid in STORY["warning_components"]:
            code = 1.0
        out.append(_sample("sentinel_component_status", code, t, sentinel_component=cid, sentinel_app=app_id))
    return out


def _group_members(ctx: dict, t: datetime) -> list[Sample]:
    out: list[Sample] = []
    for app_id, app in ctx["apps"].items():
        if not app.enabled:
            continue
        for grp in app.node_groups:
            online = STORY["group_online"].get((app_id, grp.id), grp.expected_count)
            out.append(_sample("sentinel_group_members", float(online), t, sentinel_app=app_id, group=grp.id, state="online"))
    return out


def _jenkins_agent_map(ctx: dict, t: datetime) -> list[Sample]:
    """Build agents -> controller/OC (jenkins_agent_assignment, jenkins_agents_by_controller) through
    the real join (packs/jenkins/agents.agent_map_samples), with one of each problem state: a host
    seen on two controllers, one only in agent.bat (configured, not connected), one with no
    controller at all, and two offline."""
    from sentinel.packs.jenkins.agents import AgentScan, agent_map_samples

    out: list[Sample] = []
    for app_id, app in ctx["apps"].items():
        if not app.enabled or getattr(app, "pack", None) != "jenkins":
            continue
        ctls = [c.id for c in app.components if c.role == "controller"]
        if not ctls:
            continue
        names = {c: f"{app_id}-{'aps' if i % 2 == 0 else 'dev'}-{c}" for i, c in enumerate(ctls)}
        ocs = {c: f"{app_id}-oc-{1 + i % 2}" for i, c in enumerate(ctls)}
        for grp in app.node_groups:
            if grp.role != "build_agent" or not grp.hosts:
                continue
            hosts = list(grp.hosts)
            agents: list[dict[str, str]] = []
            files: list[dict[str, str]] = []
            urls: dict[str, tuple[str, str]] = {}
            for i, h in enumerate(hosts):
                c = ctls[i % len(ctls)]
                url = f"https://{names[c]}.invalid"
                urls[url] = (names[c], ocs[c])
                tier = "aps" if "-aps-" in names[c] else "dev"
                if i == len(hosts) - 1:
                    continue                                            # unassigned
                if i == len(hosts) - 2:
                    files.append({"host": h, "controller_url": url})    # configured, not connected
                    continue
                state = "offline" if i in (3, 7) else ("busy" if i % 3 else "idle")
                agents.append({"agent": h, "controller": names[c], "oc": ocs[c], "tier": tier, "state": state})
                if i == 0 and len(ctls) > 1:                            # same host on a second controller
                    c2 = ctls[1]
                    agents.append({"agent": h, "controller": names[c2], "oc": ocs[c2], "tier": "dev", "state": "idle"})
            scan = AgentScan(agents=agents, controller_urls=urls)
            for smp in agent_map_samples(app_id, grp.id, hosts, scan, files, t):
                out.append(_sample(smp.name, smp.value, t, **smp.labels))
    return out


def _probe_agent_files(ctx: dict, t: datetime) -> list[Sample]:
    """Probe check of agent.bat / agent script: controller URL and agent name, never the -secret."""
    out: list[Sample] = []
    for app_id, app in ctx["apps"].items():
        if not app.enabled or getattr(app, "pack", None) != "jenkins":
            continue
        ctls = [c.id for c in app.components if c.role == "controller"]
        for grp in app.node_groups:
            if grp.role != "build_agent" or not grp.hosts or not ctls:
                continue
            h = grp.hosts[-2] if len(grp.hosts) > 1 else grp.hosts[0]
            c = ctls[(len(grp.hosts) - 2) % len(ctls)] if len(grp.hosts) > 1 else ctls[0]
            i = ctls.index(c)
            name = f"{app_id}-{'aps' if i % 2 == 0 else 'dev'}-{c}"
            out.append(_sample("sentinel_probe_jenkins_agent_file_ok", 1.0, t, sentinel_app=app_id, host_name=h,
                               controller_url=f"https://{name}.invalid", agent=h))
    return out


def _apps_with_pack(ctx: dict, pack: str):
    return [(a, app) for a, app in ctx["apps"].items() if app.enabled and getattr(app, "pack", None) == pack]


def _jenkins_fleet(ctx: dict, t: datetime) -> list[Sample]:
    """5 Operations Centers with 10 controllers: one controller offline, one label starving."""
    out: list[Sample] = []
    for app_id, _app in _apps_with_pack(ctx, "jenkins"):
        for n in range(1, 11):
            oc = f"{app_id}-oc-{1 + (n - 1) // 2}"
            tier = "aps" if n % 2 else "dev"
            ctl = f"{app_id}-{tier}-ctl-{n:02d}"
            down = n == 7
            out.append(_sample("jenkins_controller_up", 0.0 if down else 1.0, t, sentinel_app=app_id, oc=oc,
                               controller=ctl, tier=tier, state="offline" if down else "online"))
        for i in range(1, 6):
            oc = f"{app_id}-oc-{i}"
            r = _rng("jenkins_executors_busy_pct", oc, t)
            out.append(_sample("jenkins_executors_busy_pct", 94.0 if i == 3 else _diurnal(t, 55.0, 15.0, 5.0, r), t,
                               sentinel_app=app_id, oc=oc))
            out.append(_sample("jenkins_blocked_items", 2.0 if i != 3 else 6.0, t, sentinel_app=app_id, oc=oc))
        for lbl, cnt in (("windows-vs2022", 14.0), ("linux-docker", 3.0), ("mac-xcode", 0.0)):
            out.append(_sample("jenkins_queue_by_label", cnt, t, sentinel_app=app_id, oc=f"{app_id}-oc-1", label=lbl))
    return out


def _nexusiq_nodes(ctx: dict, t: datetime) -> list[Sample]:
    """Active/passive: node-1 serving (pool enabled), node-2 standby and down."""
    out: list[Sample] = []
    for app_id, _app in _apps_with_pack(ctx, "nexusiq"):
        for node, role, member, up, enabled in (("node-1", "primary", "demo-iq-01", 1.0, 1.0),
                                               ("node-2", "secondary", "demo-iq-02", 0.0, 0.0)):
            lb = {"sentinel_app": app_id, "node": node, "role": role, "member": member}
            out.append(_sample("nexusiq_node_up", up, t, **lb))
            out.append(_sample("avi_pool_member_enabled", enabled, t, sentinel_app=app_id,
                               sentinel_component=f"{app_id}/vip", vs=f"{app_id}-vs", member=member))
            if up:
                for check in ("database", "deadlocks", "work-directory"):
                    out.append(_sample("nexusiq_healthcheck_ok", 1.0, t, check=check, **lb))
    return out


def _bitbucket_mirrors(ctx: dict, t: datetime) -> list[Sample]:
    """APAC mirror lagging (not heard from for 25 min, not synchronized); AMER fine."""
    out: list[Sample] = []
    for app_id, _app in _apps_with_pack(ctx, "bitbucket"):
        for mirror, ok, seen in (("mirror-apac", 0.0, 1500.0), ("mirror-amer", 1.0, 20.0)):
            out.append(_sample("bitbucket_mirror_state", ok, t, sentinel_app=app_id, mirror=mirror,
                               state="SYNCHRONIZED" if ok else "OUT_OF_SYNC"))
            out.append(_sample("bitbucket_mirror_last_seen_seconds", seen, t, sentinel_app=app_id, mirror=mirror))
    return out


def _artifactory_s3(ctx: dict, t: datetime) -> list[Sample]:
    """Binary store bucket reachable but slow (over the 2 s warning)."""
    out: list[Sample] = []
    for app_id, _app in _apps_with_pack(ctx, "artifactory"):
        lb = {"sentinel_app": app_id, "bucket": f"{app_id}-filestore", "region": "eu-west-1"}
        r = _rng("s3_request_ms", app_id, t)
        out.append(_sample("s3_bucket_reachable", 1.0, t, **lb))
        out.append(_sample("s3_list_ok", 1.0, t, **lb))
        out.append(_sample("s3_request_ms", round(2600.0 + r.uniform(-150, 150), 1), t, **lb))
    return out


def _fortify_sensors(ctx: dict, t: datetime) -> list[Sample]:
    """6 ScanCentral sensors, 2 stale (down); scan jobs queued and running."""
    out: list[Sample] = []
    for app_id, _app in _apps_with_pack(ctx, "fortify"):
        for i in range(1, 7):
            out.append(_sample("fortify_sensor_up", 0.0 if i in (4, 6) else 1.0, t, sentinel_app=app_id,
                               sensor=f"{app_id}-sensor-{i:02d}"))
        out.append(_sample("fortify_scan_jobs", 9.0, t, sentinel_app=app_id, state="queued"))
        out.append(_sample("fortify_scan_jobs", 4.0, t, sentinel_app=app_id, state="running"))
    return out


def _credentials(ctx: dict, t: datetime) -> list[Sample]:
    """Credentials table: one CyberArk certificate at 9 days, one rotation failure, one unknown expiry."""
    out: list[Sample] = []
    rows = (
        ("demo-jenkins", "web-cert", "certificate", "cyberark_file", 9.0, None),
        ("demo-jenkins", "web-key", "private_key", "cyberark", 9.0, None),
        ("demo-artifactory", "svc-account", "password", "cyberark", 41.0, False),
        ("demo-bitbucket", "web-cert", "certificate", "tls", 120.0, None),
        ("demo-sonarqube", "db-password", "password", "cyberark", None, True),
    )
    for app_id, cred, kind, source, days, rotation_ok in rows:
        if app_id not in ctx["apps"]:
            continue
        base = {"sentinel_app": app_id, "credential": cred, "kind": kind, "safe": "DEMO-SAFE",
                "source": source, "owner_group": "devops-platform"}
        if kind == "private_key":
            base["paired_with"] = "web-cert"
        if days is None:
            out.append(_sample("sentinel_credential_expiry_unknown", 1.0, t, **base))
        else:
            out.append(_sample("sentinel_credential_days_left", days, t, **base))
        if rotation_ok is not None:
            out.append(_sample("sentinel_credential_rotation_ok", 1.0 if rotation_ok else 0.0, t, **base))
    return out


def _from(gen: Generator, name: str) -> Generator:
    return lambda ctx, t: [x for x in gen(ctx, t) if x.name == name]


CATALOG: dict[str, Generator] = {
    "up": _host_up,
    "system_cpu_utilization_ratio": _cpu_util,
    "system_cpu_time_seconds_total": _cpu_time,
    "system_memory_utilization_ratio": _mem_util,
    "system_filesystem_utilization_ratio": _fs_util,
    "system_network_io_bytes_total": lambda ctx, t: [
        _sample("system_network_io_bytes_total", round(t.timestamp() * 1024, 1), t, host_name=h, sentinel_app=a)
        for h, a, cid in ctx["hosts"] if cid not in STORY["no_data_components"]
    ],
    "disk_used_pct": _capacity_pct("disk_used_pct", 52.0),
    "mem_used_pct": _capacity_pct("mem_used_pct", 58.0),
    "cpu_used_pct": _capacity_pct("cpu_used_pct", 31.0),
    "otelcol_process_uptime": lambda ctx, t: [
        _sample("otelcol_process_uptime", 86400.0, t, host_name=h, sentinel_app=a, service_version="0.114.0", sentinel_agent_config_hash="demo-hash-1")
        for h, a, cid in ctx["hosts"] if cid not in STORY["no_data_components"]
    ],
    "sentinel_probe_up": lambda ctx, t: [
        _sample("sentinel_probe_up", 1.0, t, host_name=h, sentinel_app=a, sentinel_probe_version="0.1.0")
        for h, a, cid in ctx["hosts"] if cid not in STORY["no_data_components"]
    ],
    "sentinel_probe_localhost_ms": lambda ctx, t: [
        _sample("sentinel_probe_localhost_ms", 4.2, t, app=a, sentinel_app=a, host=h)
        for h, a, cid in ctx["hosts"][:10] if cid not in STORY["no_data_components"]
    ],
    "sentinel_probe_nas_ms": _nas_samples("sentinel_probe_nas_ms"),
    "avi_vs_up": _avi_samples("avi_vs_up"),
    "jenkins_agent_assignment": lambda ctx, t: [x for x in _jenkins_agent_map(ctx, t) if x.name == "jenkins_agent_assignment"],
    "jenkins_agents_by_controller": lambda ctx, t: [x for x in _jenkins_agent_map(ctx, t) if x.name == "jenkins_agents_by_controller"],
    "sentinel_probe_jenkins_agent_file_ok": _probe_agent_files,
    "avi_pool_members_up": _avi_samples("avi_pool_members_up"),
    "avi_pool_member_up": _avi_samples("avi_pool_member_up"),
    "avi_pool_members_total": _avi_samples("avi_pool_members_total"),
    "avi_vs_response_ms": _avi_samples("avi_vs_response_ms"),
    "nas_share_up": _nas_samples("nas_share_up"),
    "nas_used_pct": _nas_samples("nas_used_pct"),
    "nas_used_bytes": _nas_samples("nas_used_bytes"),
    "nas_latency_ms": _nas_samples("nas_latency_ms"),
    "url_up": _url_samples("url_up"),
    "url_response_ms": _url_samples("url_response_ms"),
    "url_duration_ms": _url_samples("url_duration_ms"),
    "url_up_reason": _url_samples("url_up_reason"),
    "url_cert_days_left": _url_samples("url_cert_days_left"),
    "kube_node_status_condition": _k8s_samples("kube_node_status_condition"),
    "kube_pod_status_phase": _k8s_samples("kube_pod_status_phase"),
    "k8s_volume_used_ratio": _k8s_samples("k8s_volume_used_ratio"),
    "kube_pod_container_status_restarts_total": _k8s_samples("kube_pod_container_status_restarts_total"),
    "postgresql_backends": _simple_comp("postgresql_backends", ("database",), 18.0),
    "postgresql_cache_hit_ratio": _simple_comp("postgresql_cache_hit_ratio", ("database",), 98.5, 0.5, 0.2),
    "postgresql_locks_waiting": _simple_comp("postgresql_locks_waiting", ("database",), 1.0, 1.0, 1.0),
    "postgresql_database_size_bytes": _simple_comp("postgresql_database_size_bytes", ("database",), 2.4e10, 1e8, 1e7),
    "postgresql_idle_in_transaction": _simple_comp("postgresql_idle_in_transaction", ("database",), 1.0, 0.5, 0.5),
    "db_replication_lag_seconds": _simple_comp("db_replication_lag_seconds", ("database",), 0.4, 0.2, 0.1),
    "db_backup_age_hours": _simple_comp("db_backup_age_hours", ("database",), 6.0, 2.0, 0.5),
    "sentinel_job_last_run_seconds": _job_samples("sentinel_job_last_run_seconds"),
    "sentinel_job_failures_total": _job_samples("sentinel_job_failures_total"),
    "sentinel_job_duration_seconds": _job_samples("sentinel_job_duration_seconds"),
    "sentinel_job_overruns_total": _job_samples("sentinel_job_overruns_total"),
    # Directory checks of the demo LDAP/SSO items (collect/pollers/directory.py in real installs).
    "sentinel_ldap_up": lambda ctx, t: [
        _sample("sentinel_ldap_up", 1.0, t, shared_id=sid, state="ok")
        for sid, item in sorted(ctx["shared"].items()) if item.kind == "ldap"
    ],
    "sentinel_sso_up": lambda ctx, t: [
        _sample("sentinel_sso_up", 1.0, t, shared_id=sid)
        for sid, item in sorted(ctx["shared"].items()) if item.kind == "sso"
    ],
    "poller_breaker_open": lambda ctx, t: [_sample("poller_breaker_open", 0.0, t, kind="avi", target="demo-avi-emea")],
    "backup_ok": lambda ctx, t: [_sample("backup_ok", 1.0, t, target="demo-pg-core")],
    "sentinel_component_status": _component_status,
    "sentinel_group_members": _group_members,
    "sentinel_demo_feed_last_run": lambda ctx, t: [_sample("sentinel_demo_feed_last_run", t.timestamp(), t)],
    "cert_expiry_days": lambda ctx, t: [
        _sample("cert_expiry_days", 9.0 if i == 0 else float(30 + i * 15), t, host=h, instance=h, sentinel_app=a)
        for i, (h, a, cid) in enumerate(ctx["hosts"][:5]) if cid not in STORY["no_data_components"]
    ],
    # Pack & generic signals
    "pack_up": _simple_app("pack_up", None, 1.0, 0.0, 0.0),
    "http_requests_total": _simple_app("http_requests_total", None, 120.0, 30.0, 10.0),
    "jvm_memory_used_bytes": _simple_app("jvm_memory_used_bytes", None, 1.2e9, 2e8, 5e7),
    "jvm_memory_max_bytes": _simple_app("jvm_memory_max_bytes", None, 2.0e9, 0.0, 0.0),
    "jenkins_queue_length": _simple_app("jenkins_queue_length", "jenkins", 6.0, 3.0, 2.0),
    "jenkins_queue_oldest_seconds": _simple_app("jenkins_queue_oldest_seconds", "jenkins", 45.0, 20.0, 5.0),
    "jenkins_busy_executors": _simple_app("jenkins_busy_executors", "jenkins", 18.0, 6.0, 2.0),
    "jenkins_build_failure_rate": _simple_app("jenkins_build_failure_rate", "jenkins", 4.5, 2.0, 1.0),
    "bitbucket_active_users": _simple_app("bitbucket_active_users", "bitbucket", 85.0, 25.0, 5.0),
    "bitbucket_git_clone_duration_ms": _simple_app("bitbucket_git_clone_duration_ms", "bitbucket", 320.0, 60.0, 20.0),
    "bitbucket_hosting_tickets_active": _simple_app("bitbucket_hosting_tickets_active", "bitbucket", 12.0, 4.0, 2.0),
    "bitbucket_mirror_sync_lag_seconds": _simple_app("bitbucket_mirror_sync_lag_seconds", "bitbucket", 3.0, 1.5, 0.5),
    "bitbucket_opensearch_up": _simple_app("bitbucket_opensearch_up", "bitbucket", 1.0, 0.0, 0.0),
    "artifactory_storage_used_pct": _simple_app("artifactory_storage_used_pct", "artifactory", 76.0, 2.0, 0.5),
    "artifactory_download_duration_ms": _simple_app("artifactory_download_duration_ms", "artifactory", 95.0, 20.0, 8.0),
    "artifactory_http_5xx_rate": _simple_app("artifactory_http_5xx_rate", "artifactory", 0.2, 0.1, 0.05),
    "artifactory_replication_lag_seconds": _simple_app("artifactory_replication_lag_seconds", "artifactory", 2700.0, 60.0, 20.0),  # 45 min behind
    "teamcity_build_queue": _simple_app("teamcity_build_queue", "teamcity", 4.0, 2.0, 1.0),
    "teamcity_build_failure_rate": _simple_app("teamcity_build_failure_rate", "teamcity", 3.0, 1.5, 0.5),
    "fortify_scan_queue_length": _simple_app("fortify_scan_queue_length", "fortify", 3.0, 1.5, 0.5),
    "fortify_scan_duration_seconds": _simple_app("fortify_scan_duration_seconds", "fortify", 140.0, 30.0, 10.0),
    "sonarqube_ce_queue_length": _simple_app("sonarqube_ce_queue_length", "sonarqube", 2.0, 1.0, 0.5),
    "sonarqube_ce_task_duration_ms": _simple_app("sonarqube_ce_task_duration_ms", "sonarqube", 1800.0, 400.0, 100.0),
    "sonarqube_es_green": _simple_app("sonarqube_es_green", "sonarqube", 1.0, 0.0, 0.0),
    "github_actions_queue_length": _simple_app("github_actions_queue_length", "github", 5.0, 2.0, 1.0),
    "github_api_latency_ms": _simple_app("github_api_latency_ms", "github", 62.0, 12.0, 4.0),
    "github_replication_ok": _simple_app("github_replication_ok", "github", 1.0, 0.0, 0.0),
    "nexusiq_eval_duration_ms": _simple_app("nexusiq_eval_duration_ms", "nexusiq", 420.0, 80.0, 25.0),
    "nexusiq_eval_errors_total": _simple_app("nexusiq_eval_errors_total", "nexusiq", 1.0, 0.5, 0.2),
    "jenkins_controller_up": _from(_jenkins_fleet, "jenkins_controller_up"),
    "jenkins_executors_busy_pct": _from(_jenkins_fleet, "jenkins_executors_busy_pct"),
    "jenkins_blocked_items": _from(_jenkins_fleet, "jenkins_blocked_items"),
    "jenkins_queue_by_label": _from(_jenkins_fleet, "jenkins_queue_by_label"),
    "nexusiq_node_up": _from(_nexusiq_nodes, "nexusiq_node_up"),
    "nexusiq_healthcheck_ok": _from(_nexusiq_nodes, "nexusiq_healthcheck_ok"),
    "avi_pool_member_enabled": _from(_nexusiq_nodes, "avi_pool_member_enabled"),
    "bitbucket_mirror_state": _from(_bitbucket_mirrors, "bitbucket_mirror_state"),
    "bitbucket_mirror_last_seen_seconds": _from(_bitbucket_mirrors, "bitbucket_mirror_last_seen_seconds"),
    "s3_bucket_reachable": _from(_artifactory_s3, "s3_bucket_reachable"),
    "s3_list_ok": _from(_artifactory_s3, "s3_list_ok"),
    "s3_request_ms": _from(_artifactory_s3, "s3_request_ms"),
    "fortify_sensor_up": _from(_fortify_sensors, "fortify_sensor_up"),
    "fortify_scan_jobs": _from(_fortify_sensors, "fortify_scan_jobs"),
    "sonarqube_ce_queue": _simple_app("sonarqube_ce_queue", "sonarqube", 12.0, 6.0, 3.0),
    "sentinel_credential_days_left": _from(_credentials, "sentinel_credential_days_left"),
    "sentinel_credential_expiry_unknown": _from(_credentials, "sentinel_credential_expiry_unknown"),
    "sentinel_credential_rotation_ok": _from(_credentials, "sentinel_credential_rotation_ok"),
}


def build_context(inv, now: datetime) -> dict:
    hosts: list[tuple[str, str, str]] = []
    for cid, comp in inv.components.items():
        if comp.kind == "server":
            app_id = cid.split("/", 1)[0]
            for h in comp.hosts:
                hosts.append((h, app_id, cid))
    for app_id, app in inv.apps.items():
        for grp in app.node_groups:
            for h in grp.hosts:
                hosts.append((h, app_id, f"{app_id}/{grp.id}"))
    return {
        "now": now,
        "apps": inv.apps,
        "components": list(inv.components.items()),
        "shared": inv.shared,
        "hosts": hosts,
        "host_os": inv.host_os,
    }


def generate_all(inv, t: datetime, now: datetime | None = None) -> list[Sample]:
    ctx = build_context(inv, now or t)
    samples: list[Sample] = []
    for gen in CATALOG.values():
        samples.extend(gen(ctx, t))
    return samples
