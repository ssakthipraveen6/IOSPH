import { useEffect, useRef, useState } from "react";
import { exportSvgAsPng } from "./exportSvg";
import { linksToDraw, pathOf } from "./mapLinks";

export interface MapNode {
  id: string;
  kind: string;
  label: string;
  app?: string | null;
  layer: string;
  declared?: boolean;
  status: string;
  changed_24h?: boolean;
  anomaly?: boolean;
  problem?: { id: string; role: string } | null;
  maintenance?: boolean;
  collapsed?: boolean;
  counts?: { count: number; ok: number; warn: number; crit: number; no_data: number };
  runbook_url?: string | null;
}

export interface MapLink {
  src: string;
  dst: string;
  kind: string;
  source: string;
  confidence?: number;
  last_seen?: string | null;
  stale?: boolean;
}

interface MapCanvasProps {
  nodes: MapNode[];
  links: MapLink[];
  layers: string[];
  selectedId?: string | null;
  highlight?: Set<string> | null;
  onSelect?: (nodeId: string) => void;
  /** File name (without .png) for "Export PNG"; the button shows when this is set. */
  exportName?: string;
}

const LAYER_LABELS: Record<string, string> = {
  edge: "Edge",
  component: "Components",
  hosts: "Hosts / K8s",
  data: "Data & NAS",
  shared: "Shared & Deps",
};

function statusColor(status: string): string {
  if (status === "critical") return "var(--crit)";
  if (status === "warning") return "var(--warn)";
  if (status === "healthy") return "var(--ok)";
  return "var(--muted)";
}

/** Layered SVG dependency map with curved connectors, health borders, badges, and keyboard navigation. */
export function MapCanvas({ nodes, links, layers, selectedId, highlight, onSelect, exportName }: MapCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(860);
  const [showAll, setShowAll] = useState(false);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect?.width;
      if (w && w > 240) setWidth(Math.round(w));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

function wrapLabel(label: string, maxChars = 22): [string, string | null] {
  if (label.length <= maxChars) return [label, null];
  let cut = -1;
  for (let i = Math.min(maxChars, label.length - 1); i >= 6; i--) {
    const ch = label[i];
    if (ch === " " || ch === "-" || ch === "/" || ch === "_") {
      cut = ch === " " ? i : i + 1;
      break;
    }
  }
  if (cut === -1) cut = maxChars;
  const line1 = label.slice(0, cut).trimEnd();
  const rest = label.slice(cut).trimStart();
  if (!rest) return [line1, null];
  const line2 = rest.length > maxChars ? `${rest.slice(0, maxChars - 1)}…` : rest;
  return [line1, line2];
}

  const activeLayers = layers.filter((l) => nodes.some((n) => n.layer === l));
  const padLeft = 108;
  const padRight = 18;
  const boxW = 168;
  const boxH = 62;
  const subRowH = 74;
  const layerGap = 16;

  const usableW = Math.max(boxW, width - padLeft - padRight);
  const colsPerRow = Math.max(1, Math.floor((usableW + 12) / (boxW + 12)));

  const pos = new Map<string, { x: number; y: number }>();
  const layerY = new Map<string, number>();
  let curY = 18;
  for (const layer of activeLayers) {
    const group = nodes.filter((n) => n.layer === layer);
    const rowsForLayer = Math.max(1, Math.ceil(group.length / colsPerRow));
    layerY.set(layer, curY);
    group.forEach((n, idx) => {
      const r = Math.floor(idx / colsPerRow);
      const c = idx % colsPerRow;
      const itemsInRow = Math.min(colsPerRow, group.length - r * colsPerRow);
      const step = usableW / Math.max(1, itemsInRow);
      const cx = padLeft + step * c + step / 2;
      const x = Math.max(padLeft, Math.min(width - padRight - boxW, cx - boxW / 2));
      const y = curY + r * subRowH;
      pos.set(n.id, { x, y });
    });
    curY += rowsForLayer * subRowH + layerGap;
  }
  const height = Math.max(180, curY + 10);

  const drawn = linksToDraw(nodes, links, selectedId, showAll);
  const hiddenCount = links.length - drawn.length;
  // Blast radius / problem chain from the parent wins; otherwise a click shows the box's path.
  const focus = highlight && highlight.size > 0 ? highlight : selectedId ? pathOf(selectedId, drawn) : null;
  const hasHighlight = Boolean(focus && focus.size > 0);
  const problemCount = drawn.filter((d) => d.problem).length;

  return (
    <div
      ref={wrapRef}
      style={{
        width: "100%",
        overflowX: "auto",
        border: "1px solid var(--line)",
        borderRadius: 8,
        background: "var(--bg)",
        padding: 8,
      }}
    >
      <div
        style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", fontSize: 11.5, color: "var(--muted)", padding: "0 4px 6px" }}
      >
        <span>Solid = from YAML</span>
        <span>Dashed = discovered</span>
        <span style={{ color: "var(--crit)", fontWeight: 700 }}>Red = problem path{problemCount > 0 ? ` (${problemCount})` : ""}</span>
        <span>Click a box to show its path</span>
        {exportName && (
          <button
            type="button"
            onClick={() => {
              setExportError(null);
              if (svgRef.current) exportSvgAsPng(svgRef.current, exportName).catch((e: Error) => setExportError(e.message));
            }}
            style={{ marginLeft: "auto", padding: "2px 8px", fontSize: 11.5, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            Export PNG
          </button>
        )}
        {exportError && <span style={{ color: "var(--crit)" }}>{exportError}</span>}
        <label style={{ marginLeft: exportName ? 0 : "auto", display: "flex", gap: 5, alignItems: "center", cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={showAll}
            onChange={(e) => setShowAll(e.target.checked)}
            aria-label="Show all lines"
          />
          Show all lines{!showAll && hiddenCount > 0 ? ` (${hiddenCount} hidden)` : ""}
        </label>
      </div>
      <svg
        ref={svgRef}
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Dependency map"
      >
        {activeLayers.map((layer) => (
          <text
            key={layer}
            x={10}
            y={(layerY.get(layer) ?? 18) + 32}
            fill="var(--muted)"
            fontSize={11}
            fontWeight={700}
          >
            {LAYER_LABELS[layer] ?? layer}
          </text>
        ))}

        {drawn.map(({ link: lk, problem }, idx) => {
          const p1 = pos.get(lk.src);
          const p2 = pos.get(lk.dst);
          if (!p1 || !p2) return null;
          const x1 = p1.x + boxW / 2;
          const y1 = p1.y + boxH / 2;
          const x2 = p2.x + boxW / 2;
          const y2 = p2.y + boxH / 2;
          const midY = (y1 + y2) / 2;
          const d = `M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}`;
          const isStatic = lk.source === "yaml" || lk.source === "hosts_file";
          const stroke = problem ? "var(--crit)" : lk.stale ? "var(--muted)" : "var(--brand)";
          const dimmed = hasHighlight && !(focus?.has(lk.src) && focus?.has(lk.dst));
          return (
            <path
              key={`${lk.src}->${lk.dst}-${idx}`}
              data-problem={problem ? "true" : undefined}
              d={d}
              fill="none"
              stroke={stroke}
              strokeWidth={dimmed ? 1 : problem ? 2.8 : 1.7}
              strokeDasharray={isStatic ? undefined : "5,4"}
              opacity={dimmed ? 0.15 : lk.stale ? 0.45 : problem ? 0.95 : 0.7}
            />
          );
        })}

        {nodes.map((n) => {
          const p = pos.get(n.id);
          if (!p) return null;
          const isSelected = selectedId === n.id;
          const dimmed = hasHighlight && !focus?.has(n.id);
          const border = statusColor(n.status);
          const badges: string[] = [];
          if (n.problem) badges.push(n.problem.role.toUpperCase());
          if (n.changed_24h) badges.push("CHG");
          if (n.anomaly) badges.push("ANOM");
          if (n.maintenance) badges.push("MAINT");

          const [line1, line2] = wrapLabel(n.label, 22);

          return (
            <g
              key={n.id}
              tabIndex={0}
              role="button"
              aria-label={`${n.label} (${n.status})`}
              style={{ cursor: "pointer", opacity: dimmed ? 0.28 : 1 }}
              onClick={() => onSelect?.(n.id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelect?.(n.id);
                }
              }}
            >
              <title>{n.label}</title>
              <rect
                x={p.x}
                y={p.y}
                width={boxW}
                height={boxH}
                rx={7}
                fill="var(--panel-solid, var(--panel))"
                stroke={border}
                strokeWidth={isSelected ? 2.6 : 1.5}
              />
              <text
                x={p.x + 10}
                y={p.y + 19}
                fill="var(--text)"
                fontSize={12}
                fontWeight={700}
              >
                {line1}
              </text>
              {line2 && (
                <text
                  x={p.x + 10}
                  y={p.y + 33}
                  fill="var(--text)"
                  fontSize={11.5}
                  fontWeight={700}
                >
                  {line2}
                </text>
              )}
              <text
                x={p.x + 10}
                y={p.y + (line2 ? 49 : 40)}
                fill={n.collapsed ? "var(--warn)" : "var(--muted)"}
                fontSize={10.5}
              >
                {n.collapsed && n.counts
                  ? `${n.counts.count} hosts (${n.counts.ok} ok) ▾`
                  : badges.length > 0
                    ? badges.join(" · ")
                    : n.kind}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
