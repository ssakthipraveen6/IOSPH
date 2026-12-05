import { useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { TimeSeries } from "../../shared/TimeSeries";
import { readApiError, useApi } from "../../shared/useApi";
import { useTimeRange } from "../../shared/useTimeRange";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle } from "../../shared/styles";

interface MetricSeries {
  labels: Record<string, string>;
  points: [number, number][];
}

interface QueryResult {
  query: string;
  series: MetricSeries[];
  degraded?: boolean;
}

interface DashboardItem {
  id: string;
  title: string;
  shared: boolean;
  panels: Array<{ title: string; queries: string[]; kind: string; unit: string }>;
}

function formatLabels(labels: Record<string, string>): string {
  const parts = Object.entries(labels).map(([k, v]) => `${k}=${v}`);
  return parts.length > 0 ? parts.join(", ") : "series";
}

/** PromQL explorer with metric name autocomplete, chart/table toggle and Add to dashboard. */
export function MetricsView() {
  const { from, to } = useTimeRange();
  const namesApi = useApi<{ names?: string[] }>("/api/metrics/names");
  const dashesApi = useApi<{ dashboards?: DashboardItem[] }>("/api/dashboards");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<QueryResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showTable, setShowTable] = useState(false);
  const [showPicker, setShowPicker] = useState(false);
  const [selectedDash, setSelectedDash] = useState("");
  const [saveNotice, setSaveNotice] = useState<string | null>(null);

  const suggestions = (namesApi.data?.names ?? [])
    .filter((n) => !query || n.toLowerCase().includes(query.toLowerCase()))
    .slice(0, 50);

  async function runQuery() {
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    setSaveNotice(null);
    const params = new URLSearchParams({
      q: query.trim(),
      from: from.toISOString(),
      to: to.toISOString(),
    });
    const r = await apiFetch(`/api/metrics/query?${params.toString()}`);
    if (!r.ok) {
      setError(await readApiError(r));
      setLoading(false);
      return;
    }
    const d = (await r.json()) as { results?: QueryResult[] };
    setResults(d.results ?? []);
    setLoading(false);
  }

  async function addToDashboard() {
    const dash = (dashesApi.data?.dashboards ?? []).find((d) => d.id === selectedDash);
    if (!dash || !query.trim()) return;
    setError(null);
    const nextPanels = [...dash.panels, { title: query.trim(), queries: [query.trim()], kind: "line", unit: "" }];
    const r = await apiFetch(`/api/dashboards/${dash.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: dash.title, shared: dash.shared, panels: nextPanels }),
    });
    if (!r.ok) {
      setError(await readApiError(r));
      return;
    }
    setSaveNotice(`Added to "${dash.title}".`);
    setShowPicker(false);
    dashesApi.reload();
  }

  const allSeries = results.flatMap((res) =>
    res.series.map((s) => ({
      label: formatLabels(s.labels),
      points: s.points,
    }))
  );
  const degraded = results.some((r) => r.degraded);
  const tableRows = allSeries.map((s) => ({
    series: s.label,
    last: s.points.length > 0 ? s.points[s.points.length - 1][1] : "No data",
  }));

  return (
    <ViewFrame
      title="Metrics explorer"
      loading={false}
      error={error}
      degraded={degraded}
      degradedWhat="metrics store"
      actions={
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            onClick={() => setShowTable((v) => !v)}
            style={{ padding: "6px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            {showTable ? "Chart" : "Table"}
          </button>
          <button
            type="button"
            onClick={() => setShowPicker((v) => !v)}
            style={{ padding: "6px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            Add to dashboard
          </button>
        </div>
      }
    >
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <input
          aria-label="PromQL query"
          list="metric-names"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Enter PromQL expression…"
          style={{ flex: 1, minWidth: 220, padding: "6px 10px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
        />
        <datalist id="metric-names">
          {suggestions.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
        <button
          type="button"
          disabled={loading}
          onClick={() => void runQuery()}
          style={{ padding: "6px 14px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
        >
          {loading ? "Running…" : "Run"}
        </button>
      </div>

      {saveNotice && (
        <div role="status" style={{ color: "var(--ok)", fontSize: 13 }}>
          {saveNotice}
        </div>
      )}

      {showPicker && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <select
            aria-label="Target dashboard"
            value={selectedDash}
            onChange={(e) => setSelectedDash(e.target.value)}
            style={inputStyle}
          >
            <option value="">Select dashboard…</option>
            {(dashesApi.data?.dashboards ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.title}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void addToDashboard()}
            style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
          >
            Save panel
          </button>
        </div>
      )}

      {allSeries.length === 0 && !loading ? (
        <EmptyState message="Enter a PromQL query and click Run to inspect metrics." />
      ) : showTable ? (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={tableRows}
            columns={[
              { key: "series", label: "Series" },
              { key: "last", label: "Last value" },
            ]}
          />
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <TimeSeries series={allSeries} />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, fontSize: 12, color: "var(--muted)" }}>
            {allSeries.map((s, idx) => (
              <span key={`${s.label}-${idx}`}>{s.label}</span>
            ))}
          </div>
        </div>
      )}
    </ViewFrame>
  );
}
