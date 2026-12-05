import { CapacityBar } from "../../shared/CapacityBar";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill } from "../../shared/StatusPill";
import { upToStatus } from "../../shared/status";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface NasShareRow extends Record<string, unknown> {
  id: string;
  app: string;
  name: string;
  up: boolean | null;
  used_pct: number | null;
  latency_ms: number | null;
  days_until_full: number | null;
}

/** NAS shares table with capacity bar, days until full and probe write latency. */
export function StorageView() {
  const { data, error, loading, degraded } = useApi<{ nas_shares?: NasShareRow[] }>("/api/avi-nas");
  const rows = data?.nas_shares ?? [];

  return (
    <ViewFrame
      title="Storage (NAS)"
      loading={loading && !data}
      error={error}
      degraded={degraded}
      degradedWhat="metrics store"
    >
      {rows.length === 0 && !loading ? (
        <EmptyState message="No NAS shares in the inventory. Add a nas_share component to an app YAML." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={rows}
            columns={[
              { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
              { key: "name", label: "Share" },
              { key: "up", label: "State", render: (r) => <StatusPill status={upToStatus(r.up)} /> },
              {
                key: "used_pct",
                label: "Used",
                render: (r) => (r.used_pct !== null ? <CapacityBar pct={r.used_pct} /> : "No data"),
              },
              {
                key: "days_until_full",
                label: "Days until full",
                render: (r) => (r.days_until_full !== null ? String(r.days_until_full) : "—"),
              },
              {
                key: "latency_ms",
                label: "Latency",
                render: (r) => (r.latency_ms !== null ? `${r.latency_ms} ms` : "No data"),
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
