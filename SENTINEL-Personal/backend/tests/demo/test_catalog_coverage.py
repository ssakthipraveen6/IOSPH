from pathlib import Path
import re

from sentinel.demo.catalog import CATALOG

ROOT = Path(__file__).parents[2]
_METRIC_PREFIXES = (
    "up",
    "system_",
    "sentinel_job_",
    "sentinel_probe_",
    "sentinel_component_status",
    "sentinel_group_members",
    "avi_",
    "nas_",
    "kube_",
    "k8s_",
    "postgresql_",
    "db_",
    "url_",
    "poller_",
    "backup_",
    "otelcol_",
    "jenkins_",
    "bitbucket_",
    "artifactory_",
    "teamcity_",
    "fortify_",
    "sonarqube_",
    "github_",
    "nexusiq_",
    "http_requests_total",
    "jvm_memory_",
    "disk_used_pct",
    "mem_used_pct",
    "cpu_used_pct",
)


def test_catalog_covers_all_queried_metrics():
    files = (
        list((ROOT / "sentinel" / "api").rglob("*.py"))
        + list((ROOT / "sentinel" / "packs").rglob("*.py"))
        + [ROOT / "sentinel" / "health" / "default_rules.py"]
        + list((ROOT / "sentinel" / "exceldash").rglob("*.py"))
    )
    found: set[str] = set()
    for p in files:
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8")
        for call in re.findall(r"(?:instant|range|scoped_instant|scoped_range|promql\s*=)[^\n)]*", txt):
            for ident in re.findall(r"\b([a-z][a-z0-9_]{1,})\b", call):
                if ident == "up" or any(ident.startswith(pre) for pre in _METRIC_PREFIXES if pre != "up"):
                    if ident not in ("sentinel_app", "sentinel_component", "sentinel_probe_version", "db_id", "db_metrics", "nas_range", "sentinel_site"):
                        found.add(ident)
    missing = sorted(m for m in found if m not in CATALOG)
    assert missing == [], f"Missing from demo catalog: {missing}"
