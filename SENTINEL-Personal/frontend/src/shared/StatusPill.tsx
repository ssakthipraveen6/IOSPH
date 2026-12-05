export type HealthStatus = "healthy" | "warning" | "critical" | "no_data" | "maintenance" | "disabled";

const LABELS: Record<HealthStatus, string> = {
  healthy: "Healthy",
  warning: "Warning",
  critical: "Critical",
  no_data: "No data",
  maintenance: "Maintenance",
  disabled: "Disabled",
};

const COLORS: Record<HealthStatus, string> = {
  healthy: "var(--ok)",
  warning: "var(--warn)",
  critical: "var(--crit)",
  no_data: "var(--nodata)",
  maintenance: "var(--maint)",
  disabled: "var(--muted)",
};

const INK_COLORS: Record<HealthStatus, string> = {
  healthy: "var(--ok-ink)",
  warning: "var(--warn-ink)",
  critical: "var(--crit-ink)",
  no_data: "var(--nodata-ink)",
  maintenance: "var(--maint-ink)",
  disabled: "var(--nodata-ink)",
};

/** `label` overrides the default text, for states such as an open incident. */
export function StatusPill({ status, label }: { status: HealthStatus; label?: string }) {
  return (
    <span
      data-status={status}
      style={{
        display: "inline-block",
        padding: "2px 8px",
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 600,
        color: INK_COLORS[status],
        background: COLORS[status],
      }}
    >
      {label ?? LABELS[status]}
    </span>
  );
}
