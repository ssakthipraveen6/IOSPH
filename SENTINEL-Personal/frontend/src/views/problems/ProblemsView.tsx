import { useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
import { Tabs } from "../../shared/Tabs";
import { useApi } from "../../shared/useApi";
import { useSetSearchParam } from "../../shared/useSearchParam";
import { ViewFrame } from "../../shared/ViewFrame";
import { CorrelationView } from "../correlation/CorrelationView";
import { IncidentsView } from "../incidents/IncidentsView";
import { IssuesView } from "../issues/IssuesView";

interface ProblemItem extends Record<string, unknown> {
  id: string;
  root: string;
  layer: string;
  confidence: number;
  folded_alerts: number;
  status: string;
  /** P1 when more than one app is hit, else P2 (same rule as the Home tile). */
  priority?: string;
}

const TABS = [
  { id: "open", label: "Open" },
  { id: "history", label: "History" },
  { id: "known", label: "Known issues" },
];

function OpenProblemsPanel() {
  const [params] = useSearchParams();
  const setParam = useSetSearchParam();
  const mapMode = params.get("view") === "map";
  const { data, error, loading } = useApi<{ problems?: ProblemItem[] }>("/api/problems");
  const priority = params.get("priority");
  // The Open tab lists open problems only (closed ones are on History); ?priority=P1 or P2
  // comes from the Home "Open problems" tile.
  const rows = (data?.problems ?? []).filter(
    (r) => r.status === "open" && (priority !== "P1" && priority !== "P2" ? true : r.priority === priority)
  );
  const totalAlerts = rows.reduce((acc, r) => acc + (r.folded_alerts || 0), 0);
  const avgConf = rows.length
    ? `${Math.round((rows.reduce((acc, r) => acc + (r.confidence || 0), 0) / rows.length) * 100)}%`
    : "—";

  if (mapMode) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "flex-end" }}>
          <button
            type="button"
            onClick={() => setParam("view", null)}
            style={{ padding: "5px 10px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
          >
            Back to split view
          </button>
        </div>
        <CorrelationView />
      </div>
    );
  }

  return (
    <ViewFrame
      title="Problems"
      loading={loading && !data}
      error={error}
      actions={
        <button
          type="button"
          onClick={() => setParam("view", "map")}
          style={{ padding: "5px 10px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12, fontWeight: 600 }}
        >
          Full-width map
        </button>
      }
    >
      {(priority === "P1" || priority === "P2") && (
        <div role="status" style={{ fontSize: 13, display: "flex", gap: 10, alignItems: "center" }}>
          Showing {priority} problems only ({priority === "P1" ? "more than one app hit" : "one app hit"}).
          <button
            type="button"
            onClick={() => setParam("priority", null)}
            style={{ padding: "3px 8px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
          >
            Show all
          </button>
        </div>
      )}
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "Open problems", value: rows.length, sublabel: "Correlated incidents", tone: "crit" },
            { label: "Folded alerts", value: totalAlerts, sublabel: "Deduplicated signals", tone: "warn" },
            { label: "Average cause confidence", value: avgConf, sublabel: "Root cause score", tone: "brand" },
          ]}
        />
      )}
      <div style={{ display: "grid", gridTemplateColumns: rows.length > 0 ? "minmax(300px, 1fr) minmax(360px, 1.3fr)" : "1fr", gap: 16, alignItems: "start" }}>
        <DataTable
          rows={rows}
          loading={loading}
          onRowClick={(r) => setParam("problem", String(r.id))}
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
        {rows.length > 0 && (
          <div style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10, background: "var(--panel)" }}>
            <CorrelationView />
          </div>
        )}
      </div>
    </ViewFrame>
  );
}

/** Consolidated Problems view with Open (split + full-width map), History, and Known issues tabs. */
export function ProblemsView() {
  return (
    <Tabs tabs={TABS} defaultTab="open">
      {(active) => {
        if (active === "history") return <IncidentsView />;
        if (active === "known") return <IssuesView />;
        return <OpenProblemsPanel />;
      }}
    </Tabs>
  );
}
