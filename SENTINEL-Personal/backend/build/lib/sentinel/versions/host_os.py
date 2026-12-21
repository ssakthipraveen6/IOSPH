"""Operating system of each server, as the probe reports it in its SBOM upload.

Stored as a pack fact (kind ``host_os``, key = host). The Versions page counts them per OS
(donut), compares each server with the other servers of its group (rule A: the version
most of the group runs) and with ``target_versions`` category ``os`` (rule B), and flags
end of support from versions/eol.yaml.
"""
from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.inventory.loader import Inventory
from sentinel.packs.facts import PackFactRow

UNASSIGNED_APP = "unassigned"
_WIN_RE = re.compile(r"Windows Server (\d{4})( R2)?", re.IGNORECASE)


def os_label(name: str, os_id: str = "", version: str = "") -> tuple[str, str, str]:
    """(label shown, eol.yaml product, eol.yaml version) for a reported OS.

    'Windows Server 2016 Datacenter' -> ('Windows Server 2016', 'windows_server', '2016')
    'Red Hat Enterprise Linux', 'rhel', '9.4' -> ('RHEL 9', 'rhel', '9')
    """
    m = _WIN_RE.search(name or "")
    if m:
        year = m.group(1) + (" R2" if m.group(2) else "")
        return f"Windows Server {year}", "windows_server", year.replace(" R2", "")
    major = (version or "").split(".", 1)[0]
    oid = (os_id or "").lower()
    if oid == "rhel" or "red hat" in (name or "").lower():
        return (f"RHEL {major}".strip(), "rhel", major)
    base = (name or os_id or "unknown").strip()
    return (f"{base} {major}".strip(), oid or base.lower().replace(" ", "_"), major)


def host_groups(inv: Inventory) -> dict[str, tuple[str, str, str]]:
    """host -> (app, group id, role). Node groups win over components for the same host."""
    out: dict[str, tuple[str, str, str]] = {}
    for app_id, app in inv.apps.items():
        for c in app.components:
            if c.kind == "server":
                for h in c.hosts:
                    out.setdefault(h, (app_id, c.id, c.role or c.id))
        for g in app.node_groups:
            for h in g.hosts:
                out[h] = (app_id, g.id, g.role or g.id)
    return out


def sbom_os(doc: dict[str, Any]) -> dict[str, str] | None:
    """The probe's OS properties from metadata.component.properties, or None."""
    comp = (doc.get("metadata") or {}).get("component") or {}
    props = {p.get("name"): p.get("value") for p in comp.get("properties") or [] if isinstance(p, dict)}
    name = str(props.get("sentinel:os_name") or "").strip()
    if not name:
        return None
    return {
        "name": name[:200],
        "id": str(props.get("sentinel:os_id") or "")[:50],
        "version": str(props.get("sentinel:os_version") or "")[:50],
        "build": str(props.get("sentinel:os_build") or "")[:50],
    }


def record_host_os(session: Session, host: str, info: dict[str, str], inv: Inventory, now: datetime) -> None:
    label, product, pversion = os_label(info["name"], info.get("id", ""), info.get("version", ""))
    app = host_groups(inv).get(host, (UNASSIGNED_APP, "", ""))[0]
    detail = json.dumps({**info, "product": product, "product_version": pversion})
    row = session.scalars(
        select(PackFactRow).where(PackFactRow.kind == "host_os", PackFactRow.key == host)
    ).first()
    if row is None:
        session.add(PackFactRow(app=app, kind="host_os", key=host, value=label, detail_json=detail, updated_at=now))
    else:
        row.app, row.value, row.detail_json, row.updated_at = app, label, detail, now
