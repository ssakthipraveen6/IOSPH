export function CapacityBar({ pct, label }: { pct: number; label?: string }) {
  const clamped = Math.max(0, Math.min(100, pct));
  const color = clamped > 95 ? "var(--crit)" : clamped > 85 ? "var(--warn)" : "var(--ok)";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 120 }}>
      <div
        style={{
          flex: 1,
          height: 8,
          background: "var(--line)",
          borderRadius: 4,
          overflow: "hidden",
        }}
      >
        <div style={{ width: `${clamped}%`, height: "100%", background: color }} />
      </div>
      <span style={{ fontSize: 12, fontVariantNumeric: "tabular-nums", minWidth: 38 }}>
        {label ?? `${Math.round(clamped)}%`}
      </span>
    </div>
  );
}
