import { useSearchParams } from "react-router-dom";
import { EmptyState } from "../../shared/EmptyState";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { ChartCard, type ExcelChartPayload } from "./ChartCard";
import { inputStyle } from "../../shared/styles";

interface ExcelAppSummary {
  app: string;
  name?: string;
  updated_at?: string | null;
  charts?: string[];
  error?: string | null;
}

interface ExcelDashListResp {
  apps?: ExcelAppSummary[];
  unknown_files?: string[];
}

interface ExcelDashDetailResp {
  app: string;
  updated_at: string | null;
  error: string | null;
  warnings: string[];
  charts: ExcelChartPayload[];
}

/** Per-app Excel dashboard view with app picker, URL-synced sort controls and chart grid. */
export function ExcelDashboardsView() {
  const [params, setParams] = useSearchParams();
  const listApi = useApi<ExcelDashListResp>("/api/excel-dashboards");

  const apps = listApi.data?.apps ?? [];
  const requestedApp = params.get("app") ?? "";
  const activeApp = (requestedApp && apps.some((a) => a.app === requestedApp) ? requestedApp : apps[0]?.app) ?? "";

  const sortBy = params.get("sort_by") ?? "";
  const sortDir = (params.get("sort_dir") as "asc" | "desc" | null) ?? "desc";
  const topN = params.get("top_n") ?? "";

  const detailQs = (() => {
    if (!activeApp) return null;
    const q = new URLSearchParams();
    if (sortBy) q.set("sort_by", sortBy);
    if (sortBy || topN || params.has("sort_dir")) q.set("sort_dir", sortDir);
    if (topN) q.set("top_n", topN);
    const s = q.toString();
    return s ? `/api/excel-dashboards/${encodeURIComponent(activeApp)}?${s}` : `/api/excel-dashboards/${encodeURIComponent(activeApp)}`;
  })();

  const detailApi = useApi<ExcelDashDetailResp>(detailQs);

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (activeApp && !next.has("app")) next.set("app", activeApp);
    setParams(next, { replace: true });
  }

  const charts = detailApi.data?.charts ?? [];
  const sortableCols = Array.from(new Set(charts.flatMap((c) => c.sortable)));
  const fileError = detailApi.data?.error;
  const wbWarnings = detailApi.data?.warnings ?? [];

  return (
    <ViewFrame
      title="App dashboards"
      error={listApi.error ?? detailApi.error}
    >
      {apps.length === 0 && !listApi.loading ? (
        <EmptyState message="No dashboard files yet. Put <app>.xlsx files in the dashboards folder (see docs/excel-dashboards.md)." />
      ) : (
        <>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "end" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Application
              <select
                value={activeApp}
                onChange={(e) => updateParam("app", e.target.value)}
                style={inputStyle}
              >
                {apps.map((a) => (
                  <option key={a.app} value={a.app}>
                    {a.name ?? a.app}
                  </option>
                ))}
              </select>
            </label>

            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Sort by
              <select
                value={sortBy}
                onChange={(e) => updateParam("sort_by", e.target.value)}
                style={inputStyle}
              >
                <option value="">As in the file</option>
                {sortableCols.map((col) => (
                  <option key={col} value={col}>
                    {col}
                  </option>
                ))}
              </select>
            </label>

            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Order
              <select
                value={sortDir}
                onChange={(e) => updateParam("sort_dir", e.target.value)}
                style={inputStyle}
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </label>

            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Show top
              <select
                value={topN}
                onChange={(e) => updateParam("top_n", e.target.value)}
                style={inputStyle}
              >
                <option value="">All</option>
                <option value="5">5</option>
                <option value="10">10</option>
                <option value="20">20</option>
                <option value="50">50</option>
              </select>
            </label>
          </div>

          {fileError && (
            <div role="status" style={{ color: "var(--warn)", fontSize: 13 }}>
              {fileError}
            </div>
          )}

          {wbWarnings.length > 0 && (
            <div style={{ color: "var(--muted)", fontSize: 12 }}>
              {wbWarnings.join(" · ")}
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 14 }}>
            {charts.map((c) => (
              <ChartCard key={c.chart} appId={activeApp} initial={c} />
            ))}
          </div>
        </>
      )}
    </ViewFrame>
  );
}
