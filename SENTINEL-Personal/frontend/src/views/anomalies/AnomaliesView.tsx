import { useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { StatTile } from "../../shared/StatTile";
import { useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";

export interface AnomalyItem extends Record<string, unknown> {
  id: string;
  app: string;
  signal: string;
  family: string;
  entity_kind: string;
  entity: string;
  detector: string;
  started: string;
  last_seen: string;
  ended: string | null;
  peak_score: number;
  confidence: "low" | "medium" | "high";
  message: string;
  verdict: string | null;
}

interface ExplainData {
  samples?: string[];
  log_patterns?: Array<{ template: string; count_10m: number; baseline_10m: number; flag: string | null }>;
  slow_queries?: Array<{ queryid: string; query_text: string; mean_ms: number; calls: number }>;
  changes?: Array<{ kind: string; id: string; summary: string; at: string | null }>;
  root_causes?: Array<{ node: string; score: number; evidence: string }>;
  ai_summary?: string | null;
  ai_configured?: boolean;
}

const LANES = [
  { id: "logs", label: "Logs" },
  { id: "slowness", label: "Slowness" },
  { id: "resource", label: "Resource" },
] as const;

export function AnomaliesView() {
  const [family, setFamily] = useState("");
  const [status, setStatus] = useState<"open" | "all">("open");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const canVerdict = useRole().atLeast("operator");
  const [verdictBusy, setVerdictBusy] = useState(false);

  const qs = new URLSearchParams({ status });
  if (family) qs.set("family", family);
  const { data, error, loading, reload } = useApi<{ anomalies?: AnomalyItem[] }>(`/api/anomalies?${qs.toString()}`);
  const rows = data?.anomalies ?? [];

  const explainApi = useApi<ExplainData>(selectedId ? `/api/anomalies/${encodeURIComponent(selectedId)}/explain` : null);

  async function submitVerdict(verdict: "not_anomaly" | "real") {
    if (!selectedId) return;
    setVerdictBusy(true);
    try {
      const r = await apiFetch(`/api/anomalies/${encodeURIComponent(selectedId)}/verdict`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ verdict }),
      });
      if (r.ok) {
        reload();
        explainApi.reload();
      }
    } finally {
      setVerdictBusy(false);
    }
  }

  return (
    <ViewFrame
      title="Anomalies"
      loading={loading && !data}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 8 }}>
          <select
            aria-label="Filter by family"
            value={family}
            onChange={(e) => setFamily(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          >
            <option value="">All families</option>
            <option value="logs">Logs</option>
            <option value="slowness">Slowness</option>
            <option value="resource">Resource</option>
            <option value="errors">Errors</option>
          </select>
          <select
            aria-label="Filter by status"
            value={status}
            onChange={(e) => setStatus(e.target.value as "open" | "all")}
            style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          >
            <option value="open">Open</option>
            <option value="all">All</option>
          </select>
        </div>
      }
    >
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
        {LANES.map((lane) => {
          const count = rows.filter((r) => r.family === lane.id).length;
          return <StatTile key={lane.id} label={lane.label} value={count} loading={loading && !data} />;
        })}
      </div>

      <DataTable
        rows={rows}
        loading={loading && !data}
        onRowClick={(r) => setSelectedId(String(r.id))}
        columns={[
          { key: "app", label: "App" },
          { key: "family", label: "Family" },
          { key: "signal", label: "Signal" },
          { key: "entity", label: "Entity" },
          { key: "detector", label: "Detector" },
          { key: "confidence", label: "Confidence" },
          { key: "peak_score", label: "Score" },
          { key: "message", label: "Summary" },
        ]}
      />

      {selectedId && (
        <section
          aria-label="Anomaly explanation"
          style={{
            padding: 14,
            borderRadius: 8,
            border: "1px solid var(--line)",
            background: "var(--panel)",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>What changed?</h3>
            <div style={{ display: "flex", gap: 8 }}>
              {canVerdict && (
                <>
                  <button type="button" disabled={verdictBusy} onClick={() => void submitVerdict("real")}>
                    Confirm real
                  </button>
                  <button type="button" disabled={verdictBusy} onClick={() => void submitVerdict("not_anomaly")}>
                    Not an anomaly
                  </button>
                </>
              )}
              <button type="button" onClick={() => setSelectedId(null)}>
                Close
              </button>
            </div>
          </div>
          {explainApi.data?.root_causes && explainApi.data.root_causes.length > 0 && (
            <div>
              <strong style={{ fontSize: 12 }}>Ranked root causes</strong>
              <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: 13 }}>
                {explainApi.data.root_causes.map((rc) => (
                  <li key={rc.node}>
                    <code>{rc.node}</code> (score {rc.score}): {rc.evidence}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {explainApi.data?.changes && explainApi.data.changes.length > 0 && (
            <div>
              <strong style={{ fontSize: 12 }}>Recent changes (24h)</strong>
              <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: 13 }}>
                {explainApi.data.changes.map((c) => (
                  <li key={c.id}>
                    [{c.kind}] {c.summary}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {explainApi.data?.log_patterns && explainApi.data.log_patterns.length > 0 && (
            <div>
              <strong style={{ fontSize: 12 }}>Top log patterns</strong>
              <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: 13 }}>
                {explainApi.data.log_patterns.map((p, idx) => (
                  <li key={idx}>
                    <code>{p.template}</code> ({p.count_10m} vs {p.baseline_10m})
                  </li>
                ))}
              </ul>
            </div>
          )}
          {explainApi.data?.ai_summary && (
            <div style={{ fontSize: 13, color: "var(--muted)" }}>
              <strong>AI summary:</strong> {explainApi.data.ai_summary}
            </div>
          )}
        </section>
      )}
    </ViewFrame>
  );
}
