export type HealthStatus =
  | "healthy"
  | "warning"
  | "degraded"
  | "critical"
  | "unreachable"
  | "stale"
  | "no_data"
  | "unknown"
  | "maintenance"
  | "disabled";

const LABELS: Record<HealthStatus, string> = {
  healthy: "Healthy",
  warning: "Warning",
  degraded: "Degraded",
  critical: "Critical",
  unreachable: "Unreachable",
  stale: "Stale",
  no_data: "No data",
  unknown: "Unknown",
  maintenance: "Maintenance",
  disabled: "Disabled",
};

const COLORS: Record<HealthStatus, string> = {
  healthy: "var(--ok)",
  warning: "var(--warn)",
  degraded: "var(--warn)",
  critical: "var(--crit)",
  unreachable: "transparent",
  stale: "#7c3aed",
  no_data: "var(--nodata)",
  unknown: "transparent",
  maintenance: "var(--maint)",
  disabled: "var(--muted)",
};

const INK_COLORS: Record<HealthStatus, string> = {
  healthy: "var(--ok-ink)",
  warning: "var(--warn-ink)",
  degraded: "var(--warn-ink)",
  critical: "var(--crit-ink)",
  unreachable: "var(--crit)",
  stale: "#ffffff",
  no_data: "var(--nodata-ink)",
  unknown: "var(--muted)",
  maintenance: "var(--maint-ink)",
  disabled: "var(--nodata-ink)",
};

const BORDERS: Partial<Record<HealthStatus, string>> = {
  unreachable: "1.5px solid var(--crit)",
  unknown: "1px dashed var(--muted)",
};

// Why a "critical" component is down when no check failed (API field down_kind, final plan C2).
// It still counts as down; only the words change.
const DOWN_KIND: Record<string, { label: string; title: string }> = {
  no_data: { label: "No data", title: "No data received. Counts as down." },
  stale: { label: "Stale", title: "Data stopped arriving. Counts as down." },
  unreachable: { label: "Unreachable", title: "SENTINEL cannot connect (DNS, refused, timeout or TLS). Counts as down." },
};

/** `label` overrides the default text, for states such as an open incident. */
export function StatusPill({
  status,
  label,
  title,
  downKind,
}: {
  status: HealthStatus;
  label?: string;
  title?: string;
  downKind?: string | null;
}) {
  const dk = status === "critical" && downKind ? DOWN_KIND[downKind] : undefined;
  return (
    <span
      data-status={status}
      data-down-kind={dk ? downKind ?? undefined : undefined}
      title={title ?? dk?.title}
      style={{
        display: "inline-block",
        padding: "2px 8px",
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 600,
        color: INK_COLORS[status],
        background: COLORS[status],
        border: BORDERS[status],
      }}
    >
      {label ?? dk?.label ?? LABELS[status]}
    </span>
  );
}
