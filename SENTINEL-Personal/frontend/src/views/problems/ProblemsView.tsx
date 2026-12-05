import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface ProblemItem extends Record<string, unknown> {
  id: string;
  root: string;
  layer: string;
  confidence: number;
  folded_alerts: number;
  status: string;
}

export function ProblemsView() {
  const { data, error, loading } = useApi<{ problems?: ProblemItem[] }>("/api/problems");
  const rows = data?.problems ?? [];

  return (
    <ViewFrame title="Problems" loading={loading && !data} error={error}>
      <DataTable
        rows={rows}
        loading={loading}
        columns={[
          { key: "root", label: "Root" },
          { key: "layer", label: "Layer" },
          { key: "confidence", label: "Confidence" },
          { key: "folded_alerts", label: "Folded alerts" },
          {
            key: "id",
            label: "Evidence",
            render: (r) => (
              <a href={`/api/problems/${r.id}/evidence?format=html`} target="_blank" rel="noreferrer">
                HTML
              </a>
            ),
          },
        ]}
      />
    </ViewFrame>
  );
}
