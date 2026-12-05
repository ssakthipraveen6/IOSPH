import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { MissedPanel } from "./MissedPanel";

export function ManagementView() {
  const { data, error, loading } = useApi<{ apps?: Array<Record<string, unknown>> }>("/api/management?days=30");
  const apps = data?.apps ?? [];

  return (
    <ViewFrame title="Management summary (30d)" loading={loading && !data} error={error}>
      <DataTable
        rows={apps}
        loading={loading}
        columns={[
          { key: "app", label: "App" },
          { key: "incidents", label: "Incidents" },
          { key: "changes", label: "Changes" },
          { key: "availability_pct", label: "Availability %" },
          { key: "mttr_minutes", label: "MTTR (min)" },
        ]}
      />
      <div style={{ marginTop: 14 }}>
        <MissedPanel />
      </div>
    </ViewFrame>
  );
}
