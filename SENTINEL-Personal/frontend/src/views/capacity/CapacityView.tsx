import { useState } from "react";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { inputStyle } from "../../shared/styles";
import { ViewFrame } from "../../shared/ViewFrame";

interface CapacityApiItem {
  metric: string;
  host: string;
  mount: string;
  current_pct: number;
  slope_pct_per_day: number;
  hits_limit_at: string | null;
  confidence?: "low" | "medium" | "high";
}

interface CapacityRow extends Record<string, unknown> {
  host: string;
  resource: string;
  current_pct: number;
  days_until_full: number | null;
  slope_pct_per_day: number;
  confidence: string;
}

function daysUntil(iso: string | null): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso) - Date.now();
  if (Number.isNaN(ms)) return null;
  return Math.max(0, Math.round(ms / 86_400_000));
}

function runwayStatus(days: number | null): HealthStatus {
  if (days === null) return "healthy";
  if (days < 14) return "critical";
  if (days < 30) return "warning";
  return "healthy";
}

/** Capacity runway forecast table with 30/60/90 day horizon picker. */
export function CapacityView() {
  const [horizon, setHorizon] = useState<30 | 60 | 90>(30);
  const { data, error, loading } = useApi<{ items?: CapacityApiItem[] }>(`/api/capacity?horizon_days=${horizon}`);

  const rows: CapacityRow[] = (data?.items ?? [])
    .map((item) => ({
      host: item.host,
      resource: item.mount ? `${item.metric} (${item.mount})` : item.metric,
      current_pct: item.current_pct,
      days_until_full: daysUntil(item.hits_limit_at),
      slope_pct_per_day: item.slope_pct_per_day,
      confidence: item.confidence ?? "low",
    }))
    .sort((a, b) => (a.days_until_full ?? Number.MAX_SAFE_INTEGER) - (b.days_until_full ?? Number.MAX_SAFE_INTEGER));

  return (
    <ViewFrame
      title="Capacity & runway"
      error={error}
      actions={
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
          Horizon
          <select
            value={horizon}
            onChange={(e) => setHorizon(Number(e.target.value) as 30 | 60 | 90)}
            style={inputStyle}
          >
            <option value={30}>30 days</option>
            <option value={60}>60 days</option>
            <option value={90}>90 days</option>
          </select>
        </label>
      }
    >
      {rows.length === 0 && !loading ? (
        <EmptyState message="No capacity forecasts yet. Resource usage trends appear once hosts report metrics." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={rows}
            columns={[
              { key: "host", label: "Host", render: (r) => <EntityLink kind="host" id={r.host} /> },
              { key: "resource", label: "Mount / Resource" },
              { key: "current_pct", label: "Used now", render: (r) => `${r.current_pct}%` },
              {
                key: "days_until_full",
                label: "Days until full",
                render: (r) => (r.days_until_full !== null ? String(r.days_until_full) : "—"),
              },
              {
                key: "slope_pct_per_day",
                label: "Trend",
                render: (r) => `${r.slope_pct_per_day >= 0 ? "+" : ""}${r.slope_pct_per_day}%/day`,
              },
              {
                key: "confidence",
                label: "Confidence",
                render: (r) => (
                  <span title="Based on how much history there is: under 3 days is low, 14 days or more is high.">
                    {r.confidence[0].toUpperCase() + r.confidence.slice(1)}
                  </span>
                ),
              },
              {
                key: "state",
                label: "State",
                render: (r) => <StatusPill status={runwayStatus(r.days_until_full)} />,
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
