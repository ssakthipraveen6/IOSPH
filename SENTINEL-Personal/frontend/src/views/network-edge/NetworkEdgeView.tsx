import { useNavigate } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill } from "../../shared/StatusPill";
import { upToStatus } from "../../shared/status";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface VirtualServiceRow extends Record<string, unknown> {
  id: string;
  app: string;
  name: string;
  up: boolean | null;
  pool_up: number | null;
  pool_total: number | null;
  p95_ms: number | null;
  vip_vs_local_ms: number | null;
}

/** Avi virtual services table with pool health, p95 latency and VIP vs localhost delta. */
export function NetworkEdgeView() {
  const navigate = useNavigate();
  const { data, error, loading, degraded } = useApi<{ virtual_services?: VirtualServiceRow[] }>("/api/avi-nas");
  const rows = data?.virtual_services ?? [];

  return (
    <ViewFrame
      title="Network edge (Avi)"
      loading={loading && !data}
      error={error}
      degraded={degraded}
      degradedWhat="metrics store"
    >
      {rows.length === 0 && !loading ? (
        <EmptyState message="No Avi virtual services in the inventory. Add an avi_vs component to an app YAML." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={rows}
            onRowClick={(r) => navigate(`/apps/${r.app}`)}
            columns={[
              { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
              { key: "name", label: "Virtual service" },
              { key: "up", label: "State", render: (r) => <StatusPill status={upToStatus(r.up)} /> },
              {
                key: "pool_up",
                label: "Pool members",
                render: (r) =>
                  r.pool_up !== null && r.pool_total !== null ? `${r.pool_up} / ${r.pool_total}` : "No data",
              },
              {
                key: "p95_ms",
                label: "p95 (ms)",
                render: (r) => (r.p95_ms !== null ? String(r.p95_ms) : "No data"),
              },
              {
                key: "vip_vs_local_ms",
                label: "VIP vs local",
                render: (r) =>
                  r.vip_vs_local_ms !== null
                    ? `${r.vip_vs_local_ms >= 0 ? "+" : ""}${r.vip_vs_local_ms} ms`
                    : "No data",
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
