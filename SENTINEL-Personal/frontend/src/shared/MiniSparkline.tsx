/** Compact inline SVG sparkline for service cards and DORA trend cells. */
export function MiniSparkline({
  values,
  width = 120,
  height = 28,
  color = "var(--brand)",
}: {
  values: number[];
  width?: number;
  height?: number;
  color?: string;
}) {
  if (!values || values.length < 2) {
    return (
      <span style={{ fontSize: 11, color: "var(--muted)", display: "inline-block", width, textAlign: "center" }}>
        —
      </span>
    );
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pad = 2;
  const pts = values
    .map((v, i) => {
      const x = pad + (i / (values.length - 1)) * (width - pad * 2);
      const y = height - pad - ((v - min) / span) * (height - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" style={{ display: "block", flexShrink: 0 }}>
      <polyline fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" points={pts} />
    </svg>
  );
}

/** Horizontal distribution bar for agent versions or status proportions. */
export function DistributionBar({
  segments,
}: {
  segments: Array<{ label: string; count: number; color?: string }>;
}) {
  const total = segments.reduce((acc, s) => acc + s.count, 0);
  if (total === 0) return null;
  const palette = ["var(--brand)", "var(--warn)", "var(--crit)", "var(--demo)", "var(--nodata)"];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div
        className="well-inset"
        style={{ display: "flex", height: 12, overflow: "hidden", borderRadius: 6 }}
      >
        {segments.map((s, idx) => (
          <div
            key={s.label}
            title={`${s.label}: ${s.count}`}
            style={{
              width: `${(s.count / total) * 100}%`,
              background: s.color ?? palette[idx % palette.length],
              height: "100%",
            }}
          />
        ))}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: 12, color: "var(--muted)" }}>
        {segments.map((s, idx) => (
          <span key={s.label} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: 2,
                background: s.color ?? palette[idx % palette.length],
                display: "inline-block",
              }}
            />
            <strong>{s.label}</strong>: {s.count}
          </span>
        ))}
      </div>
    </div>
  );
}
