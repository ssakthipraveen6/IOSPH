export interface DonutSlice {
  label: string;
  value: number;
  color?: string;
}

const DEFAULT_COLORS = ["var(--ok)", "var(--warn)", "var(--crit)", "var(--nodata)", "var(--brand)"];

export function Donut({
  slices,
  onSelect,
}: {
  slices: DonutSlice[];
  onSelect?: (label: string) => void;
}) {
  const total = slices.reduce((acc, s) => acc + s.value, 0);
  if (total === 0) {
    return <div style={{ color: "var(--muted)", fontSize: 12 }}>No data</div>;
  }

  let offset = 0;
  const r = 36;
  const c = 2 * Math.PI * r;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
      <svg width="96" height="96" viewBox="0 0 96 96">
        {slices.map((s, idx) => {
          const frac = s.value / total;
          const dash = frac * c;
          const el = (
            <circle
              key={s.label}
              cx="48"
              cy="48"
              r={r}
              fill="transparent"
              stroke={s.color ?? DEFAULT_COLORS[idx % DEFAULT_COLORS.length]}
              strokeWidth="12"
              strokeDasharray={`${dash} ${c - dash}`}
              strokeDashoffset={-offset}
              style={{ cursor: onSelect ? "pointer" : "default" }}
              onClick={() => onSelect?.(s.label)}
            />
          );
          offset += dash;
          return el;
        })}
      </svg>
      <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
        {slices.map((s, idx) => (
          <div
            key={s.label}
            onClick={() => onSelect?.(s.label)}
            style={{ display: "flex", alignItems: "center", gap: 6, cursor: onSelect ? "pointer" : "default" }}
          >
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: 2,
                background: s.color ?? DEFAULT_COLORS[idx % DEFAULT_COLORS.length],
              }}
            />
            <span>{s.label}:</span>
            <strong>{s.value}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}
