"""Turn a host's established TCP connections (sent by sentinel-probe) into dependency links.

A row says "this host talks to <peer>:<port>" (direction ``client``) or "<peer> talks to
this host on <port>" (``server``). Either way the link points from the client to the
server, kind ``connects_to``, source ``probe``. The peer becomes:

- ``host:<name>`` when its IP is in a hosts file (``ansible_host=``),
- ``avi:<vs>`` when it is the address of an Avi virtual service (discovered ``has_address``),
- ``ip:<address>`` otherwise (shown as "not in inventory").
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import ipaddress
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.inventory.depmap import Link, host_node
from sentinel.inventory.loader import Inventory

MAX_ROWS = 500


@dataclass(frozen=True)
class ConnRow:
    peer: str
    port: int
    direction: str  # client | server
    count: int


def parse_rows(raw: Iterable[Any]) -> list[ConnRow]:
    """Validate the probe's rows; drop anything malformed. At most MAX_ROWS."""
    out: list[ConnRow] = []
    for r in list(raw)[:MAX_ROWS]:
        if not isinstance(r, dict):
            continue
        try:
            peer = str(ipaddress.ip_address(str(r.get("peer", ""))))
            port = int(r.get("port"))
            count = max(1, int(r.get("count", 1)))
        except (TypeError, ValueError):
            continue
        direction = r.get("direction")
        if direction not in ("client", "server") or not 0 < port < 65536:
            continue
        out.append(ConnRow(peer, port, direction, count))
    return out


def vip_index(session: Session) -> dict[str, str]:
    """Avi VIP address -> avi:<vs> node, from discovered ``has_address`` links."""
    from sentinel.inventory.links import DiscoveredLinkRow

    rows = session.scalars(select(DiscoveredLinkRow).where(DiscoveredLinkRow.kind == "has_address")).all()
    return {r.dst[3:]: r.src for r in rows if r.dst.startswith("ip:")}


def peer_node(ip: str, inventory: Inventory, vips: dict[str, str]) -> str:
    ip_to_host = {v: h for h, v in inventory.host_ip.items()}
    if ip in ip_to_host:
        return host_node(ip_to_host[ip])
    if ip in vips:
        return vips[ip]
    return f"ip:{ip}"


def connection_links(host: str, rows: list[ConnRow], inventory: Inventory, vips: dict[str, str], now: datetime) -> list[tuple[Link, dict]]:
    """(link, detail) for each row; detail keeps the port and connection count."""
    me = host_node(host)
    ip_to_host = {v: h for h, v in inventory.host_ip.items()}
    out: list[tuple[Link, dict]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        peer = host_node(ip_to_host[r.peer]) if r.peer in ip_to_host else vips.get(r.peer, f"ip:{r.peer}")
        if peer == me:
            continue
        src, dst = (me, peer) if r.direction == "client" else (peer, me)
        if (src, dst) in seen:
            continue
        seen.add((src, dst))
        out.append((Link(src, dst, "connects_to", "probe", 0.9, now), {"port": r.port, "count": r.count}))
    return out


def record_connections(session: Session, host: str, raw_rows: Iterable[Any], inventory: Inventory, now: datetime) -> int:
    from sentinel.inventory.links import record_links

    rows = parse_rows(raw_rows)
    pairs = connection_links(host, rows, inventory, vip_index(session), now)
    n = 0
    for link, detail in pairs:
        n += record_links(session, [link], now, detail=detail)
    return n
