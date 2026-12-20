import { useMemo, useState } from "react";
import { useApi } from "../../shared/useApi";
import { formatTime } from "../../shared/time";
import { Skeleton } from "../../shared/Skeleton";

interface MapNode {
  id: string;
  kind: string;
  label: string;
  app: string | null;
  declared: boolean;
}

interface MapLink {
  from: string;
  to: string;
  kind: string;
  source: string;
  confidence: number;
  last_seen: string | null;
}

interface MapResponse {
  nodes: MapNode[];
  links: MapLink[];
}

const DECLARED_SOURCES = new Set(["yaml", "hosts_file"]);
const SOURCE_LABEL: Record<string, string> = {
  avi: "Avi pool",
  probe: "Server connections / mounts",
  k8s: "Kubernetes volumes",
  traces: "Traces",
};
const KIND_LABEL: Record<string, string> = {
  routes_to: "routes to",
  connects_to: "connects to",
  mounts: "mounts",
  calls: "calls",
};

const cell = { padding: "6px 8px", borderBottom: "1px solid var(--line)", verticalAlign: "top" } as const;

/** Links SENTINEL found itself (not written in the YAML), with where they came from and when they were last seen. */
export function DiscoveredPanel() {
  const { data, error, loading } = useApi<MapResponse>("/api/inventory/map");
  const [source, setSource] = useState("");
  const nodes = useMemo(() => new Map((data?.nodes ?? []).map((n) => [n.id, n])), [data]);
  const discovered = useMemo(
    () => (data?.links ?? []).filter((l) => !DECLARED_SOURCES.has(l.source) && (!source || l.source === source)),
    [data, source]
  );
  const sources = Array.from(new Set((data?.links ?? []).map((l) => l.source).filter((s) => !DECLARED_SOURCES.has(s))));

  function nodeCell(id: string) {
    const n = nodes.get(id);
    return (
      <>
        <span style={{ fontFamily: "monospace" }}>{n?.label ?? id}</span>
        {n?.app ? <span style={{ color: "var(--muted)" }}> ({n.app})</span> : null}
        {n && !n.declared ? (
          <span style={{ marginLeft: 6, fontSize: 11, border: "1px dotted var(--warn)", borderRadius: 4, padding: "0 4px", color: "var(--warn)" }}>
            not in inventory
          </span>
        ) : null}
      </>
    );
  }

  return (
    <section aria-label="Discovered dependencies" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <h2 style={{ fontSize: 16, margin: "8px 0 0" }}>Discovered dependencies</h2>
      <div style={{ fontSize: 13, color: "var(--muted)" }}>
        Links SENTINEL found without anyone writing them in YAML. Correlation and blast radius use them like declared ones.
      </div>
      <div>
        <select aria-label="Filter by discovery source" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="">All sources</option>
          {sources.map((s) => (
            <option key={s} value={s}>
              {SOURCE_LABEL[s] ?? s}
            </option>
          ))}
        </select>
      </div>
      {loading && !data && <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={60} radius={8} /></div>}
      {error && <div role="alert" style={{ fontSize: 13, color: "var(--crit)" }}>{error}</div>}
      {data && discovered.length === 0 && (
        <div role="status" style={{ fontSize: 13 }}>
          Nothing discovered yet. Avi pool discovery, the probe's connection report and Kubernetes volume discovery fill this in.
        </div>
      )}
      {discovered.length > 0 && (
        <div style={{ overflowX: "auto", maxHeight: 420 }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th style={cell}>From</th>
                <th style={cell}>Link</th>
                <th style={cell}>To</th>
                <th style={cell}>Found by</th>
                <th style={cell}>Last seen</th>
              </tr>
            </thead>
            <tbody>
              {discovered.map((l) => (
                <tr key={`${l.source}|${l.from}|${l.to}|${l.kind}`}>
                  <td style={cell}>{nodeCell(l.from)}</td>
                  <td style={{ ...cell, borderBottomStyle: "dashed" }}>{KIND_LABEL[l.kind] ?? l.kind}</td>
                  <td style={cell}>{nodeCell(l.to)}</td>
                  <td style={cell}>{SOURCE_LABEL[l.source] ?? l.source}</td>
                  <td style={cell}>{l.last_seen ? formatTime(l.last_seen, "short") : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
