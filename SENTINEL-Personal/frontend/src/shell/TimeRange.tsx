import { useTimeRange, type TimeRangeKey } from "../shared/useTimeRange";

const RANGES: TimeRangeKey[] = ["15m", "1h", "6h", "24h", "7d", "30d"];

export function TimeRange() {
  const { key, set } = useTimeRange();
  return (
    <div style={{ display: "inline-flex", border: "1px solid var(--line)", borderRadius: 6, overflow: "hidden" }}>
      {RANGES.map((r) => (
        <button
          key={r}
          type="button"
          onClick={() => set(r)}
          style={{
            padding: "4px 8px",
            fontSize: 11,
            fontWeight: 600,
            border: "none",
            cursor: "pointer",
            background: key === r ? "var(--brand)" : "transparent",
            color: key === r ? "var(--brand-ink)" : "var(--muted)",
          }}
        >
          {r}
        </button>
      ))}
    </div>
  );
}
