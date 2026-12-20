import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";

export interface SelfSlo extends Record<string, unknown> {
  id: string;
  title: string;
  unit: string;
  value: number | null;
  target: number | null;
  higher_is_better: boolean;
  status: string;
  reason: string | null;
}

const STATUS_TEXT: Record<string, { text: string; color: string }> = {
  healthy: { text: "Meets target", color: "var(--ok)" },
  warning: { text: "Misses target", color: "var(--warn)" },
  no_target: { text: "Target not set", color: "var(--muted)" },
  unknown: { text: "Not measured", color: "var(--muted)" },
};

function fmt(v: number | null, unit: string): string {
  if (v === null || v === undefined) return "—";
  return unit ? `${v} ${unit}` : String(v);
}

// SENTINEL's own service levels (final plan E5): measured values only, from /api/platform/slos.
export function SelfSloTable() {
  const { data, error } = useApi<{ slos?: SelfSlo[] }>("/api/platform/slos");
  if (error) {
    return <div style={{ fontSize: 13, color: "var(--muted)" }}>Could not load SENTINEL's own service levels: {error}</div>;
  }
  const rows = data?.slos ?? [];
  if (rows.length === 0) return null;
  return (
    <DataTable
      rows={rows}
      columns={[
        { key: "title", label: "Measure" },
        { key: "value", label: "Now", render: (r) => fmt(r.value, r.unit) },
        {
          key: "target",
          label: "Target",
          render: (r) => (r.target === null ? "—" : `${r.higher_is_better ? "≥" : "≤"} ${fmt(r.target, r.unit)}`),
        },
        {
          key: "status",
          label: "State",
          render: (r) => {
            const s = STATUS_TEXT[r.status] ?? { text: r.status, color: "var(--muted)" };
            return (
              <span title={r.reason ?? undefined} style={{ color: s.color, fontWeight: 600 }}>
                {s.text}
              </span>
            );
          },
        },
        { key: "reason", label: "Note", render: (r) => r.reason ?? "" },
      ]}
    />
  );
}
