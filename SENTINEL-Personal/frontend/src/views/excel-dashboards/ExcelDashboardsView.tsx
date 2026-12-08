import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { KpiStrip } from "../../shared/KpiStrip";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { useBootstrap } from "../../shell/useBootstrap";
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

interface ExcelAppStatRow extends Record<string, unknown> {
  app: string;
  name?: string;
  updated_at: string | null;
  chart_count: number;
  row_count: number;
  fields: string[];
  error: string | null;
}

interface ExcelStatsResp {
  total_apps: number;
  total_charts: number;
  total_rows: number;
  visible_columns: string[];
  apps: ExcelAppStatRow[];
}

/** Per-app Excel dashboard view with stats overview, .xlsx upload, app picker, sort controls and chart grid. */
export function ExcelDashboardsView() {
  const [params, setParams] = useSearchParams();
  const boot = useBootstrap();
  const isAdmin = boot.data?.user?.role === "admin";
  const listApi = useApi<ExcelDashListResp>("/api/excel-dashboards");
  const statsApi = useApi<ExcelStatsResp>("/api/excel-dashboards/stats");
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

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

  async function handleUpload(file: File) {
    setUploading(true);
    setUploadMsg(null);
    try {
      const r = await apiFetch(`/api/excel-dashboards/upload?filename=${encodeURIComponent(file.name)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      });
      if (!r.ok) {
        setUploadMsg(await readApiError(r));
        return;
      }
      const res = (await r.json()) as { app: string; charts: number; rows: number };
      setUploadMsg(`Uploaded ${res.app}.xlsx (${res.charts} charts, ${res.rows} rows).`);
      listApi.reload();
      statsApi.reload();
      detailApi.reload();
      updateParam("app", res.app);
    } finally {
      setUploading(false);
    }
  }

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

  const stats = statsApi.data;
  const showAllStats = !requestedApp && Boolean(stats && stats.apps.length > 0);

  return (
    <ViewFrame
      title="App dashboards"
      error={listApi.error ?? detailApi.error}
      actions={
        isAdmin ? (
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "5px 12px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: "var(--panel)",
              color: "var(--text)",
              fontSize: 12,
              fontWeight: 600,
              cursor: uploading ? "wait" : "pointer",
            }}
          >
            {uploading ? "Uploading..." : "Upload .xlsx"}
            <input
              type="file"
              accept=".xlsx"
              aria-label="Upload Excel dashboard"
              disabled={uploading}
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) void handleUpload(f);
              }}
            />
          </label>
        ) : undefined
      }
    >
      {uploadMsg && (
        <div role="status" style={{ padding: "8px 12px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--panel)", fontSize: 13 }}>
          {uploadMsg}
        </div>
      )}

      {showAllStats && stats && (
        <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <KpiStrip
            items={[
              { label: "Apps with Excel data", value: stats.total_apps },
              { label: "Total charts", value: stats.total_charts },
              { label: "Total rows", value: stats.total_rows },
              {
                label: "Visible fields filter",
                value: stats.visible_columns.length > 0 ? stats.visible_columns.join(", ") : "All columns",
              },
            ]}
          />
          <DataTable
            rows={stats.apps}
            columns={[
              {
                key: "app",
                label: "App",
                render: (row) => (
                  <button
                    type="button"
                    onClick={() => updateParam("app", String(row.app))}
                    style={{ border: "none", background: "transparent", color: "var(--brand)", fontWeight: 600, cursor: "pointer", padding: 0 }}
                  >
                    {String(row.name ?? row.app)}
                  </button>
                ),
              },
              { key: "chart_count", label: "Charts" },
              { key: "row_count", label: "Rows" },
              {
                key: "fields",
                label: "Visible fields",
                render: (row) => (Array.isArray(row.fields) && row.fields.length > 0 ? row.fields.join(", ") : "—"),
              },
              {
                key: "updated_at",
                label: "Updated",
                render: (row) => (row.updated_at ? new Date(String(row.updated_at)).toLocaleString() : "—"),
              },
            ]}
          />
        </section>
      )}

      {apps.length === 0 && !listApi.loading ? (
        <EmptyState message="No dashboard files yet. Put <app>.xlsx files in the dashboards folder (see docs/guides/excel-dashboards.md)." />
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
