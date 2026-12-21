from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ThresholdRule:
    """Default health rule for a component kind."""

    metric: str
    op: Literal[">", "<"]
    threshold: float
    severity: Literal["warning", "critical"]
    reason: str


DEFAULT_RULES: dict[str, list[ThresholdRule]] = {
    "server": [
        ThresholdRule("disk_used_pct", ">", 95.0, "critical", "Disk usage over 95%"),
        ThresholdRule("disk_used_pct", ">", 85.0, "warning", "Disk usage over 85%"),
        ThresholdRule("cpu_10m_pct", ">", 85.0, "warning", "CPU over 85% for 10 min"),
        ThresholdRule("mem_used_pct", ">", 90.0, "warning", "Memory over 90%"),
    ],
    "database": [
        ThresholdRule("db_up", "<", 1.0, "critical", "Database not reachable"),
        ThresholdRule("db_connections_ratio", ">", 0.80, "warning", "Connections over 80% of max"),
    ],
    "avi_vs": [
        ThresholdRule("avi_vs_up", "<", 1.0, "critical", "Virtual service down"),
        ThresholdRule("avi_pool_members_up", "<", 1.0, "critical", "0 pool members up"),
    ],
    "url": [
        ThresholdRule("url_up", "<", 1.0, "critical", "URL unreachable"),
        ThresholdRule("url_cert_days_left", "<", 3.0, "critical", "TLS certificate expires in under 3 days"),
        ThresholdRule("url_cert_days_left", "<", 14.0, "warning", "TLS certificate expires in under 14 days"),
        ThresholdRule("url_response_ms", ">", 2000.0, "warning", "Response time over 2 s"),
    ],
    "nas_share": [
        ThresholdRule("nas_up", "<", 1.0, "critical", "NAS not reachable"),
        ThresholdRule("nas_used_pct", ">", 95.0, "critical", "NAS used over 95%"),
        ThresholdRule("nas_used_pct", ">", 85.0, "warning", "NAS used over 85%"),
    ],
    "custom_check": [
        ThresholdRule("custom_check_status", ">", 1.5, "critical", "Custom check critical or timed out"),
        ThresholdRule("custom_check_status", ">", 0.5, "warning", "Custom check warning"),
    ],
}
