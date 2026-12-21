"""Discover which NAS exports each Kubernetes namespace mounts (NFS persistent volumes).

Reads the cluster API with a read-only token (get/list on persistentvolumes):

- ``spec.nfs.server`` / ``spec.nfs.path`` (in-tree NFS volumes), or
- ``spec.csi`` with driver ``nfs.csi.k8s.io``: ``volumeAttributes.server`` / ``share``
  (plus ``subdir`` when set),

and ``spec.claimRef.namespace`` for the namespace. A volume's path is matched to the
longest NAS export in the inventory that contains it, so ``/vol/art/pvc-123`` maps to the
``/vol/art`` export. Paths in no export become ``nas:<server>:<path>`` (not in inventory).
Field names follow the Kubernetes core/v1 API.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable

import httpx

from sentinel.inventory.depmap import Link, k8s_node, nas_node

CSI_NFS_DRIVERS = {"nfs.csi.k8s.io"}


@dataclass(frozen=True)
class NfsVolume:
    namespace: str
    claim: str
    server: str
    path: str


def nfs_volumes(pv_list: dict[str, Any]) -> list[NfsVolume]:
    out: list[NfsVolume] = []
    for pv in pv_list.get("items", []) or []:
        spec = pv.get("spec") or {}
        claim = spec.get("claimRef") or {}
        ns = claim.get("namespace")
        if not ns:
            continue
        server = path = None
        if spec.get("nfs"):
            server, path = spec["nfs"].get("server"), spec["nfs"].get("path")
        elif (spec.get("csi") or {}).get("driver") in CSI_NFS_DRIVERS:
            attrs = spec["csi"].get("volumeAttributes") or {}
            server, path = attrs.get("server"), attrs.get("share")
            if path and attrs.get("subdir"):
                path = f"{path.rstrip('/')}/{attrs['subdir'].lstrip('/')}"
        if server and path:
            out.append(NfsVolume(str(ns), str(claim.get("name", "")), str(server), str(path)))
    return out


def match_export(path: str, exports: Iterable[str]) -> str | None:
    """Longest export path that is ``path`` or a parent of it."""
    p = path.rstrip("/") or "/"
    best = None
    for e in exports:
        e2 = e.rstrip("/") or "/"
        if (p == e2 or p.startswith(e2 + "/")) and (best is None or len(e2) > len(best)):
            best = e2
    return best


def volume_links(cluster: str, volumes: list[NfsVolume], exports: Iterable[str], now: datetime) -> list[Link]:
    exports = list(exports)
    seen: set[tuple[str, str]] = set()
    out: list[Link] = []
    for v in volumes:
        exp = match_export(v.path, exports)
        dst = nas_node(exp) if exp else f"nas:{v.server}:{v.path.rstrip('/')}"
        src = k8s_node(cluster, v.namespace)
        if (src, dst) in seen:
            continue
        seen.add((src, dst))
        out.append(Link(src, dst, "mounts", "k8s", 1.0, now))
    return out


def list_persistent_volumes(api_url: str, token: str, http: httpx.Client) -> dict[str, Any]:
    r = http.get(f"{api_url.rstrip('/')}/api/v1/persistentvolumes", headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()
