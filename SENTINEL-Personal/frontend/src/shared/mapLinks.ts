/** Which map lines to draw, and the path of a selected box (used by MapCanvas). */
import type { MapLink, MapNode } from "./MapCanvas";

export interface DrawnLink {
  link: MapLink;
  /** Both ends are on an open problem or critical: drawn red and thicker. */
  problem: boolean;
}

function isBad(n: MapNode | undefined): boolean {
  return Boolean(n && (n.problem || n.status === "critical"));
}

/**
 * Links worth drawing. Leaves out the app-to-part "has" links (the app box owns everything
 * on the map, so they only add a fan of lines), app "uses" links to a shared item that a
 * component already links to, host-to-host and host-to-IP lines, and repeated links between
 * the same two boxes. "showAll"
 * keeps them; links that touch the selected box are always kept.
 */
export function linksToDraw(nodes: MapNode[], links: MapLink[], selectedId?: string | null, showAll = false): DrawnLink[] {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const pairSeen = new Set<string>();
  const nonAppInto = new Set<string>();
  for (const lk of links) {
    if (byId.get(lk.src)?.kind !== "app") nonAppInto.add(lk.dst);
  }
  const out: DrawnLink[] = [];
  for (const lk of links) {
    if (!byId.has(lk.src) || !byId.has(lk.dst)) continue;
    const pair = [lk.src, lk.dst].sort().join("|");
    if (pairSeen.has(pair)) continue;
    const touchesSelected = Boolean(selectedId) && (lk.src === selectedId || lk.dst === selectedId);
    if (!showAll && !touchesSelected) {
      // Host-to-host (and host-to-IP) lines found by the probes: shown once a host is selected.
      const hostish = (k?: string) => k === "host" || k === "ip";
      if (hostish(byId.get(lk.src)?.kind) && hostish(byId.get(lk.dst)?.kind)) continue;
      const fromApp = byId.get(lk.src)?.kind === "app";
      if (fromApp && lk.kind === "has") continue;
      if (fromApp && lk.kind === "uses" && nonAppInto.has(lk.dst)) continue;
    }
    pairSeen.add(pair);
    out.push({ link: lk, problem: isBad(byId.get(lk.src)) && isBad(byId.get(lk.dst)) });
  }
  return out;
}

/** The selected box, everything it needs (downstream, any depth) and what uses it directly. */
export function pathOf(selectedId: string, drawn: DrawnLink[]): Set<string> {
  const out = new Set<string>([selectedId]);
  const queue = [selectedId];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    for (const { link } of drawn) {
      if (link.src === cur && !out.has(link.dst)) {
        out.add(link.dst);
        queue.push(link.dst);
      }
    }
  }
  for (const { link } of drawn) {
    if (link.dst === selectedId) out.add(link.src);
  }
  return out;
}
