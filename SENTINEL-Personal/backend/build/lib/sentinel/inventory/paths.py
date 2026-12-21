"""Auto-derived network connectivity matrix from inventory + manual overrides (`connectivity.yaml`)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from sentinel.inventory.loader import Inventory

_DEFAULT_PORTS: dict[str, int] = {
    "postgresql": 5432,
    "oracle": 1521,
    "sqlserver": 1433,
    "nas_share": 445,
    "ldap": 636,
    "avi_vs": 443,
}


@dataclass
class NetworkPath:
    id: str
    src: str
    dst: str
    host: str
    port: int | None
    protocol: str
    source: str = "inventory"  # inventory | manual
    expect: str = "open"       # open | blocked
    checks: list[str] = field(default_factory=lambda: ["dns", "tcp"])
    disabled: bool = False


def _extract_host_port(comp: Any) -> tuple[str | None, int | None, str]:
    hosts = getattr(comp, "hosts", None) or []
    raw = str(hosts[0]).strip() if hosts else ""
    from sentinel.setup_check import is_placeholder

    if not raw or is_placeholder(raw):
        return None, None, getattr(comp, "kind", "tcp")
    kind = getattr(comp, "kind", "")
    if raw.startswith("http://") or raw.startswith("https://"):
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        port = parts.port or (443 if scheme == "https" else 80)
        return parts.hostname, port, scheme
    port = getattr(comp, "port", None)
    if port is None:
        if kind == "database":
            port = _DEFAULT_PORTS.get(getattr(comp, "engine", "postgresql"), 5432)
        elif kind == "nas_share":
            port = 2049 if raw.startswith("/") else 445
        elif kind == "avi_vs":
            port = 443
    return raw, port, kind or "tcp"


def derive_paths(
    inv: Inventory,
    manual_paths: list[dict[str, Any]] | None = None,
) -> list[NetworkPath]:
    """Derive ``from -> to (host:port)`` connectivity paths from inventory and apply manual overrides."""
    by_id: dict[str, NetworkPath] = {}

    for app_id, app in inv.apps.items():
        if not getattr(app, "enabled", True):
            continue
        url_comps = [c for c in app.components if c.kind == "url" and c.enabled]
        db_comps = [c for c in app.components if c.kind == "database" and c.enabled]
        nas_comps = [c for c in app.components if c.kind == "nas_share" and c.enabled]
        avi_comps = [c for c in app.components if c.kind == "avi_vs" and c.enabled]

        # Node groups & server components -> app's own URL, DB, NAS, Avi targets
        sources = [f"{app_id}/{g.id}" for g in app.node_groups if g.enabled] + [
            f"{app_id}/{c.id}" for c in app.components if c.kind == "server" and c.enabled
        ]
        targets = [*url_comps, *db_comps, *nas_comps, *avi_comps]
        for src in sources:
            for tgt in targets:
                host, port, proto = _extract_host_port(tgt)
                if not host:
                    continue
                pid = f"auto:{src}->{app_id}/{tgt.id}:{port or 0}"
                checks = ["dns", "tcp", "tls", "http"] if proto in ("https", "http") else ["dns", "tcp"]
                by_id[pid] = NetworkPath(
                    id=pid,
                    src=src,
                    dst=f"{app_id}/{tgt.id}",
                    host=host,
                    port=port,
                    protocol=proto,
                    source="inventory",
                    checks=checks,
                )

        # App -> depends_on_apps URL components
        for dep_app_id in getattr(app, "depends_on_apps", None) or []:
            dep_app = inv.apps.get(dep_app_id)
            if not dep_app:
                continue
            for tgt in [c for c in dep_app.components if c.kind == "url" and c.enabled]:
                host, port, proto = _extract_host_port(tgt)
                if not host:
                    continue
                pid = f"auto:app:{app_id}->{dep_app_id}/{tgt.id}:{port or 0}"
                by_id[pid] = NetworkPath(
                    id=pid,
                    src=f"app:{app_id}",
                    dst=f"{dep_app_id}/{tgt.id}",
                    host=host,
                    port=port,
                    protocol=proto,
                    source="inventory",
                    checks=["dns", "tcp", "tls", "http"] if proto in ("https", "http") else ["dns", "tcp"],
                )

    # Apply manual additions / overrides / disables / expect: blocked
    for entry in manual_paths or []:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("id") or "").strip()
        if not pid:
            continue
        if entry.get("disable"):
            if pid in by_id:
                by_id[pid].disabled = True
            continue
        raw_to = str(entry.get("to") or "").strip()
        host, port = raw_to, None
        if ":" in raw_to and not raw_to.startswith("http"):
            h, p_str = raw_to.rsplit(":", 1)
            host = h
            port = int(p_str) if p_str.isdigit() else None
        expect = str(entry.get("expect") or "open").lower()
        checks = ["tcp"] if expect == "blocked" else list(entry.get("check") or ["dns", "tcp"])
        by_id[pid] = NetworkPath(
            id=pid,
            src=str(entry.get("from") or ""),
            dst=raw_to,
            host=host,
            port=port,
            protocol="tcp" if expect == "blocked" else str(entry.get("protocol") or "tcp"),
            source="manual",
            expect=expect,
            checks=checks,
        )

    return [p for p in by_id.values() if not p.disabled]


# Final plan D1: probe hosts per source group that run the path checks (not every host).
PROBE_HOSTS_PER_GROUP = 3


def load_manual_paths(inventory_dir: Any) -> list[dict[str, Any]]:
    """Entries of ``<inventory>/connectivity.yaml`` (``paths:`` list); empty when the file is absent."""
    from pathlib import Path

    import yaml

    if not inventory_dir:
        return []
    f = Path(inventory_dir) / "connectivity.yaml"
    if not f.is_file():
        return []
    doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    items = doc.get("paths") if isinstance(doc, dict) else None
    return [e for e in (items or []) if isinstance(e, dict)]


def probe_paths_for_host(
    host: str,
    source: str,
    source_hosts: list[str],
    paths: list[NetworkPath],
) -> list[dict[str, Any]]:
    """Paths the probe on ``host`` checks: those whose ``src`` is the host's group or
    component (``app/id``), only on the first PROBE_HOSTS_PER_GROUP hosts of that group."""
    sample = sorted(h for h in source_hosts if h)[:PROBE_HOSTS_PER_GROUP]
    if host not in sample:
        return []
    out = []
    for p in paths:
        if p.disabled or p.src != source or not p.host or not p.port:
            continue
        out.append({"id": p.id, "host": p.host, "port": int(p.port), "expect": p.expect})
    return sorted(out, key=lambda e: e["id"])
