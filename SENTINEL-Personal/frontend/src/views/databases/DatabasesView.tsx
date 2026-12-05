import { useNavigate } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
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
  const { data, error, loading } = useApi<{ databases?: DbRow[] }>("/api/databases");
  const rows = data?.databases ?? [];

  return (
    <ViewFrame title="Databases" loading={loading && !data} error={error}>
      <DataTable
        rows={rows}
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
