import { Skeleton } from "./Skeleton";

export function StatTile({
  label,
  value,
  unit = "",
  loading = false,
}: {
  label: string;
  value: string | number | null | undefined;
  unit?: string;
  loading?: boolean;
}) {
  return (
    <div
      style={{
        background: "var(--panel)",
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
      }}
    >
      <div style={{ fontSize: 12, color: "var(--muted)" }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
        {loading ? (
          <Skeleton width={60} height={24} />
        ) : value === null || value === undefined ? (
          "No data"
        ) : (
          `${value}${unit}`
        )}
      </div>
    </div>
  );
}
