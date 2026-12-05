import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

export function SlosView() {
  const { data, error, loading } = useApi<{ slos?: Array<Record<string, unknown>> }>("/api/slos");
  const slos = data?.slos ?? [];

  return (
    <ViewFrame title="Service Level Objectives" loading={loading && !data} error={error}>
      <DataTable
        rows={slos}
        loading={loading}
        columns={[
          { key: "app", label: "App" },
          { key: "objective", label: "Objective %" },
          { key: "sli", label: "SLI %" },
          { key: "budget_left_pct", label: "Budget left %" },
        ]}
      />
    </ViewFrame>
  );
}
