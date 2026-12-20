import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { nodePath } from "../../shared/EntityLink";
import { MapCanvas, type MapLink, type MapNode } from "../../shared/MapCanvas";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { WhatChangedPanel } from "../../shared/WhatChangedPanel";
import { formatTime } from "../../shared/time";
import { Skeleton } from "../../shared/Skeleton";

interface AppMapPayload {
  app: string;
  at: string;
  as_of?: string;
  degraded?: boolean;
  layers: string[];
  nodes: MapNode[];
  links: MapLink[];
}

interface AppMapTabProps {
  appId: string;
}

/** Interactive App Map tab with Blast Radius highlighting, time selector, group expand, and node inspector. */
export function AppMapTab({ appId }: AppMapTabProps) {
  const [at, setAt] = useState<"now" | "1h" | "6h" | "24h">("now");
  const [expand, setExpand] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [blastMode, setBlastMode] = useState(false);

  const qs = new URLSearchParams({ at });
  if (expand) qs.set("expand", expand);
  const { data, loading, error } = useApi<AppMapPayload>(
    `/api/apps/${encodeURIComponent(appId)}/map?${qs.toString()}`
  );

  const nodes = data?.nodes ?? [];
  const links = useMemo(() => data?.links ?? [], [data?.links]);
  const selected = nodes.find((n) => n.id === selectedId) ?? null;

  // Open on the problem: select the root box once, the first time the map loads with one.
  const autoSelected = useRef(false);
  useEffect(() => {
    if (autoSelected.current || !data) return;
    autoSelected.current = true;
    const root = data.nodes.find((n) => n.problem?.role === "root");
    if (root) setSelectedId(root.id);
  }, [data]);

  const highlight = useMemo(() => {
    if (!blastMode || !selectedId) return null;
    const rev = new Map<string, string[]>();
    for (const lk of links) {
      const list = rev.get(lk.dst) ?? [];
      list.push(lk.src);
      rev.set(lk.dst, list);
    }
    const visited = new Set<string>([selectedId]);
    const queue = [selectedId];
    while (queue.length > 0) {
      const cur = queue.shift()!;
      for (const parent of rev.get(cur) ?? []) {
        if (!visited.has(parent)) {
          visited.add(parent);
          queue.push(parent);
        }
      }
    }
    return visited;
  }, [blastMode, selectedId, links]);

  function handleSelect(nodeId: string) {
    const node = nodes.find((n) => n.id === nodeId);
    if (node?.collapsed) {
      setExpand((prev) => (prev === nodeId ? null : nodeId));
    }
    setSelectedId(nodeId);
  }

  const needs = selected ? links.filter((l) => l.src === selected.id).map((l) => l.dst) : [];
  const neededBy = selected ? links.filter((l) => l.dst === selected.id).map((l) => l.src) : [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <span style={{ fontSize: 12, color: "var(--muted)" }}>Snapshot:</span>
          {(["now", "1h", "6h", "24h"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setAt(t)}
              style={{
                padding: "4px 9px",
                borderRadius: 5,
                border: `1px solid ${at === t ? "var(--brand)" : "var(--line)"}`,
                background: at === t ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                color: at === t ? "var(--brand)" : "var(--text)",
                fontSize: 12,
                fontWeight: at === t ? 700 : 500,
                cursor: "pointer",
              }}
            >
              {t}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          {expand && (
            <button
              type="button"
              onClick={() => setExpand(null)}
              style={{ padding: "4px 10px", borderRadius: 5, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12, cursor: "pointer" }}
            >
              Collapse group
            </button>
          )}
          <button
            type="button"
            disabled={!selectedId}
            onClick={() => setBlastMode((v) => !v)}
            style={{
              padding: "4px 10px",
              borderRadius: 5,
              border: `1px solid ${blastMode ? "var(--crit)" : "var(--line)"}`,
              background: blastMode ? "color-mix(in srgb, var(--crit) 14%, transparent)" : "var(--panel)",
              color: blastMode ? "var(--crit)" : "var(--text)",
              fontSize: 12,
              fontWeight: 600,
              cursor: selectedId ? "pointer" : "not-allowed",
            }}
          >
            {blastMode ? "Blast radius: ON" : "Blast radius"}
          </button>
        </div>
      </div>

      {at !== "now" && data?.as_of && (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>
          Showing state as of {formatTime(data.as_of, "time")}
        </div>
      )}
      {data?.degraded && (
        <div
          role="status"
          style={{
            padding: "8px 12px",
            borderRadius: 6,
            border: "1px solid var(--warn)",
            background: "var(--panel)",
            color: "var(--warn)",
            fontSize: 13,
            fontWeight: 600,
          }}
        >
          Live status unavailable, showing topology only
        </div>
      )}
      {error && <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{error}</div>}
      {loading && !data && <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={240} radius={8} /></div>}

      {data && (
        <div style={{ display: "grid", gridTemplateColumns: selected ? "1fr 310px" : "1fr", gap: 14, alignItems: "start" }}>
          <MapCanvas
            nodes={nodes}
            links={links}
            layers={data.layers}
            selectedId={selectedId}
            highlight={highlight}
            onSelect={handleSelect}
            exportName={`${appId}-map-${at}`}
          />

          {selected && (
            <aside
              style={{
                border: "1px solid var(--line)",
                borderRadius: 8,
                padding: 14,
                background: "var(--panel)",
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <strong style={{ fontSize: 14 }}>{selected.label}</strong>
                <StatusPill status={(selected.status as HealthStatus) || "no_data"} />
              </div>
              <div style={{ fontSize: 12, color: "var(--muted)" }}>
                Kind: {selected.kind} · Layer: {selected.layer}
              </div>
              {selected.problem && (
                <div style={{ fontSize: 12, color: "var(--crit)" }}>
                  Problem {selected.problem.id} ({selected.problem.role})
                </div>
              )}
              {selected.changed_24h && <div style={{ fontSize: 12, color: "var(--warn)" }}>Changed in last 24h</div>}
              {selected.anomaly && <div style={{ fontSize: 12, color: "var(--warn)" }}>Open anomaly</div>}

              <div style={{ fontSize: 12 }}>
                <strong>Needs ({needs.length}):</strong>{" "}
                <span style={{ color: "var(--muted)" }}>{needs.length ? needs.join(", ") : "none"}</span>
              </div>
              <div style={{ fontSize: 12 }}>
                <strong>Needed by ({neededBy.length}):</strong>{" "}
                <span style={{ color: "var(--muted)" }}>{neededBy.length ? neededBy.join(", ") : "none"}</span>
              </div>

              {selected.runbook_url && (
                <a
                  href={selected.runbook_url}
                  target="_blank"
                  rel="noreferrer"
                  style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}
                >
                  Open runbook ↗
                </a>
              )}
              {nodePath(selected.id) && (
                <Link to={nodePath(selected.id)!} style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}>
                  Open entity page →
                </Link>
              )}
              <WhatChangedPanel
                app={appId}
                component={selected.id.startsWith(`${appId}/`) ? selected.id : null}
                host={selected.id.startsWith("host:") ? selected.id.slice(5) : null}
                limit={5}
              />
            </aside>
          )}
        </div>
      )}
      {data && !selected && <WhatChangedPanel app={appId} />}
    </div>
  );
}
