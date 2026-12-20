import { useNavigate, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip, KpiStripSkeleton } from "../../shared/KpiStrip";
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
  const [params] = useSearchParams();
  const vsFilter = params.get("vs")?.toLowerCase() ?? "";
  const { data, error, loading, degraded } = useApi<{ virtual_services?: VirtualServiceRow[] }>("/api/avi-nas");
  const allRows = data?.virtual_services ?? [];
  const rows = vsFilter
    ? allRows.filter((r) => r.name.toLowerCase().includes(vsFilter) || r.id.toLowerCase().includes(vsFilter))
    : allRows;
  const upCount = rows.filter((r) => r.up === true).length;
  const degradedPools = rows.filter((r) => r.pool_up !== null && r.pool_total !== null && r.pool_up < r.pool_total).length;
  const latencies = rows.map((r) => r.p95_ms).filter((v): v is number => v !== null);
  const meanLatency = latencies.length ? `${(latencies.reduce((a, b) => a + b, 0) / latencies.length).toFixed(1)} ms` : "—";
  const worstVips = [...rows].filter((r) => r.p95_ms !== null).sort((a, b) => (b.p95_ms ?? 0) - (a.p95_ms ?? 0)).slice(0, 5);
  const downCount = rows.length - upCount;

  return (
    <ViewFrame
      title="Network edge (Avi)"
      loading={loading && !data}
      error={error}
      degraded={degraded}
      degradedWhat="metrics store"
    >
      {loading && !data && <KpiStripSkeleton count={4} />}
      {rows.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 12, alignItems: "stretch" }}>
          <KpiStrip
            items={[
              { label: "Monitored VIPs", value: rows.length, sublabel: `${upCount} / ${rows.length} passing`, tone: upCount === rows.length ? "ok" : "warn" },
              { label: "Mean VIP Latency", value: meanLatency, sublabel: "End-to-end p95", tone: "brand" },
              { label: "Degraded Pools", value: degradedPools, sublabel: "Partial member capacity", tone: degradedPools > 0 ? "warn" : "ok" },
              { label: "Availability", value: rows.length ? `${Math.round((upCount / rows.length) * 100)}%` : "—", sublabel: "Edge VIP health", tone: upCount === rows.length ? "ok" : "crit" },
            ]}
          />
          <div className="kpi-card" style={{ borderTop: "3px solid var(--ok)", minWidth: 210 }}>
            <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)", marginBottom: 6 }}>
              VIP State Distribution
            </div>
            <Donut
              slices={[
                { label: "UP", value: upCount, color: "var(--ok)" },
                ...(downCount > 0 ? [{ label: "DOWN", value: downCount, color: "var(--crit)" }] : []),
              ]}
            />
          </div>
        </div>
      )}

      {worstVips.length > 0 && (
        <div className="kpi-card" style={{ borderTop: "3px solid var(--brand)", display: "flex", flexDirection: "column", gap: 10 }}>
          <div>
            <div style={{ fontSize: 14, fontWeight: 700 }}>Worst Latency VIPs (Top 5 Slowest Endpoints)</div>
            <div style={{ fontSize: 12, color: "var(--muted)" }}>Edge-to-backend latency attribution per virtual service</div>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))", gap: 10 }}>
            {worstVips.map((v) => {
              const localMs =
                v.p95_ms !== null && v.vip_vs_local_ms !== null ? Math.max(0, Number((v.p95_ms - v.vip_vs_local_ms).toFixed(1))) : null;
              return (
                <div
                  key={v.id}
                  className="well-inset"
                  onClick={() => navigate(`/apps/${v.app}`)}
                  style={{ cursor: "pointer", padding: "10px 12px", display: "flex", flexDirection: "column", gap: 4 }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, fontWeight: 700 }}>
                    <span>{v.name}</span>
                    <span style={{ color: "var(--warn)" }}>{v.p95_ms} ms</span>
                  </div>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>app: {v.app}</div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginTop: 4 }}>
                    <span style={{ color: "var(--muted)" }}>VIP p95:</span>
                    <strong>{v.p95_ms} ms</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                    <span style={{ color: "var(--muted)" }}>Local backend:</span>
                    <strong>{localMs !== null ? `${localMs} ms` : "—"}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                    <span style={{ color: "var(--muted)" }}>Edge overhead (Δ):</span>
                    <strong>{v.vip_vs_local_ms !== null ? `+${v.vip_vs_local_ms} ms` : "—"}</strong>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11 }}>
                    <span style={{ color: "var(--muted)" }}>Pool members:</span>
                    <strong>{v.pool_up ?? "—"} / {v.pool_total ?? "—"}</strong>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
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
