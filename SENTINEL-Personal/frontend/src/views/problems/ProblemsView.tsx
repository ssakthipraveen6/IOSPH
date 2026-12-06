import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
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
  const totalAlerts = rows.reduce((acc, r) => acc + (r.folded_alerts || 0), 0);
  const avgConf = rows.length
    ? `${Math.round((rows.reduce((acc, r) => acc + (r.confidence || 0), 0) / rows.length) * 100)}%`
    : "—";

  return (
    <ViewFrame title="Problems" loading={loading && !data} error={error}>
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "Active Problems", value: rows.length, sublabel: "Correlated incidents", tone: "crit" },
            { label: "Folded Alerts", value: totalAlerts, sublabel: "Deduplicated signals", tone: "warn" },
            { label: "Avg RCA Confidence", value: avgConf, sublabel: "Root cause score", tone: "brand" },
          ]}
        />
      )}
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
