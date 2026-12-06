import { toneVar, type KpiTone } from "./status";

/** Tactile horizontal meter bar with percentage label. */
export function Meter({
  pct,
  tone = "ok",
  label,
}: {
  pct: number | null | undefined;
  tone?: KpiTone;
  label?: string;
}) {
  if (pct === null || pct === undefined || Number.isNaN(pct)) {
    return <span style={{ color: "var(--muted)", fontSize: 12 }}>—</span>;
  }
  const clamped = Math.max(0, Math.min(100, pct));
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 110 }}>
      <div className="well-inset" style={{ flex: 1, height: 8, overflow: "hidden", borderRadius: 4 }}>
        <div
          style={{
            width: `${clamped}%`,
            height: "100%",
            background: toneVar(tone),
            borderRadius: 4,
          }}
        />
      </div>
      <span style={{ fontSize: 12, fontWeight: 600, minWidth: 42, textAlign: "right" }}>
        {label ?? `${Math.round(clamped)}%`}
      </span>
    </div>
  );
}

/** Compact grid of node status cells (for Bitbucket clusters or agent pools). */
export function CellGrid({
  cells,
  columns = 8,
}: {
  cells: Array<{ name: string; tone: KpiTone; note?: string }>;
  columns?: number;
}) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
        gap: 4,
      }}
    >
      {cells.map((c) => (
        <div
          key={c.name}
          title={c.note ? `${c.name}: ${c.note}` : c.name}
          style={{
            height: 18,
            borderRadius: 4,
            background: toneVar(c.tone),
            opacity: 0.9,
          }}
        />
      ))}
    </div>
  );
}

/** 30-day availability square strip (met, degraded, outage, maintenance). */
export function AvailabilityCalendar({
  rows,
}: {
  rows: Array<{ app: string; days: Array<{ day: number; state: "met" | "degraded" | "outage" | "maintenance" }> }>;
}) {
  const colorFor = (s: string) =>
    s === "met"
      ? "var(--ok)"
      : s === "degraded"
      ? "var(--warn)"
      : s === "outage"
      ? "var(--crit)"
      : "var(--maint)";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {rows.map((r) => (
        <div key={r.app} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
          <span style={{ fontSize: 12, fontWeight: 600, minWidth: 140 }}>{r.app}</span>
          <div style={{ display: "flex", gap: 3, flexWrap: "wrap" }}>
            {r.days.map((d) => (
              <span
                key={d.day}
                title={`${r.app} Day ${d.day}: ${d.state}`}
                style={{
                  width: 10,
                  height: 14,
                  borderRadius: 2,
                  background: colorFor(d.state),
                  display: "inline-block",
                }}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

/** 24h vertical bar chart using SVG. */
export function ColumnsChart({
  values,
  labels,
  height = 110,
}: {
  values: number[];
  labels?: string[];
  height?: number;
}) {
  if (!values.length) {
    return <div style={{ color: "var(--muted)", fontSize: 12 }}>No data</div>;
  }
  const max = Math.max(1, ...values);
  const w = 460;
  const barW = w / values.length;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} style={{ width: "100%", height, display: "block" }}>
      {values.map((v, i) => {
        const bh = Math.max(2, (v / max) * (height - 16));
        return (
          <rect
            key={i}
            x={i * barW + 2}
            y={height - bh - 4}
            width={Math.max(2, barW - 4)}
            height={bh}
            rx={2}
            fill="var(--brand)"
            opacity={0.85}
          >
            <title>{labels?.[i] ? `${labels[i]}: ${v}` : String(v)}</title>
          </rect>
        );
      })}
    </svg>
  );
}
