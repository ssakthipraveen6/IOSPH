"""Probe configuration loader."""
from __future__ import annotations
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


@dataclass
class ProbeConfig:
    host: str
    app: str
    component: str
    otlp_endpoint: str = "http://127.0.0.1:4318"
    localhost_url: str | None = None
    nas_paths: list[str] = field(default_factory=list)
    nas_write_dir: str | None = None
    watch_paths: list[str] = field(default_factory=list)
    packages: bool = True
    packages_interval_seconds: int = 86400
    interval_seconds: int = 60
    dns_host: str | None = None
    ntp_server: str | None = None
    # Ingest token for the SBOM upload and for the collector it launches.
    # Production: fetched from CyberArk CCP with this host's client certificate.
    # Staging: may come from the SENTINEL_INGEST_TOKEN environment variable.
    ccp_url: str | None = None
    ccp_app_id: str | None = None
    ccp_safe: str | None = None
    ccp_object: str | None = None
    ccp_client_cert: str | None = None
    ccp_client_key: str | None = None
    ca_bundle: str | None = None
    check_timeout_seconds: float = 10.0
    sbom_url: str | None = None
    # Dependency discovery: established TCP connections, sent to connections_url.
    connections: bool = True
    connections_url: str | None = None
    connections_interval_seconds: int = 300
    ignore_ports: list[int] = field(default_factory=lambda: [22, 3389, 5985, 5986, 4317, 4318])
    ignore_ips: list[str] = field(default_factory=list)
    # Optional Final Plan checks (empty = off):
    paths: list[dict[str, Any]] = field(default_factory=list)
    services: list[str] = field(default_factory=list)
    cert_paths: list[str] = field(default_factory=list)
    jenkins_agent_files: list[str] = field(default_factory=list)
    state_file: str = "probe-state.json"

    @classmethod
    def from_file(cls, path: Path) -> "ProbeConfig | None":
        if not path.is_file():
            return None
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
