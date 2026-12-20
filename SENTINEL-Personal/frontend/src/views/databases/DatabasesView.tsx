import { useNavigate, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip, KpiStripSkeleton } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface DbRow extends Record<string, unknown> {
  id: string;
  app: string;
  engine: string;
  status: HealthStatus;
}

export function DatabasesView() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const statusFilter = params.get("status");
  const { data, error, loading } = useApi<{ databases?: DbRow[] }>("/api/databases", { keepPreviousData: true });
  const rows = data?.databases ?? [];
  const filtered = statusFilter ? rows.filter((r) => r.status === statusFilter) : rows;
  const healthyCount = rows.filter((r) => r.status === "healthy").length;
  const warnCount = rows.filter((r) => r.status === "warning").length;
  const critCount = rows.filter((r) => r.status === "critical").length;

  return (
    <ViewFrame title="Databases" loading={loading && !data} error={error}>
      {loading && !data && <KpiStripSkeleton count={4} />}
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "Database Instances", value: rows.length, sublabel: statusFilter ? "Click to show all" : "Discovered DBs", tone: "brand", to: "/databases" },
            { label: "Healthy", value: healthyCount, sublabel: "Normal latency & locks", tone: "ok", to: "/databases?status=healthy" },
            { label: "Warning", value: warnCount, sublabel: "Elevated usage", tone: warnCount > 0 ? "warn" : "ok", to: "/databases?status=warning" },
            { label: "Critical", value: critCount, sublabel: "Immediate attention", tone: critCount > 0 ? "crit" : "ok", to: "/databases?status=critical" },
          ]}
        />
      )}
      {rows.length > 0 && (
        <div className="kpi-card">
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Database health breakdown</div>
          <Donut
            slices={[
              { label: "Healthy", value: healthyCount, color: "var(--ok)" },
              { label: "Warning", value: warnCount, color: "var(--warn)" },
              { label: "Critical", value: critCount, color: "var(--crit)" },
            ]}
            onSelect={(label) => {
              const map: Record<string, string> = {
                Healthy: "/databases?status=healthy",
                Warning: "/databases?status=warning",
                Critical: "/databases?status=critical",
              };
              if (map[label]) navigate(map[label]);
            }}
          />
        </div>
      )}
      <DataTable
        rows={filtered}
        loading={loading}
        onRowClick={(r) => navigate(`/databases/${r.id}`)}
        columns={[
          { key: "id", label: "Database", render: (r) => <EntityLink kind="database" id={r.id} /> },
          { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
          { key: "engine", label: "Engine" },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
        ]}
      />
    </ViewFrame>
  );
}
