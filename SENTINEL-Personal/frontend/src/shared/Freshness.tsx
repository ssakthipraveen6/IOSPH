interface FreshnessProps {
  updatedAt?: string | null;
  source?: string;
  degraded?: boolean;
}

/** Freshness badge: green < 2 min, amber < 10 min, red >= 10 min or degraded. */
export function Freshness({ updatedAt, source, degraded = false }: FreshnessProps) {
  if (degraded) {
    return (
      <span
        data-testid="freshness-badge"
        style={{
          fontSize: 11,
          padding: "1px 7px",
          borderRadius: 999,
          border: "1px solid var(--crit)",
          color: "var(--crit)",
          whiteSpace: "nowrap",
        }}
      >
        degraded
      </span>
    );
  }
  if (!updatedAt) return null;
  const ts = new Date(updatedAt).getTime();
  if (Number.isNaN(ts)) return null;
  const ageSec = Math.max(0, Math.round((Date.now() - ts) / 1000));
  const color = ageSec < 120 ? "var(--ok)" : ageSec < 600 ? "var(--warn)" : "var(--crit)";
  const label =
    ageSec < 60
      ? `${ageSec} s ago`
      : ageSec < 3600
        ? `${Math.round(ageSec / 60)} min ago`
        : `${Math.round(ageSec / 3600)} h ago`;

  return (
    <span
      data-testid="freshness-badge"
      style={{
        fontSize: 11,
        padding: "1px 7px",
        borderRadius: 999,
        border: `1px solid ${color}`,
        color,
        whiteSpace: "nowrap",
      }}
    >
      updated {label}
      {source ? `, from ${source}` : ""}
    </span>
  );
}
