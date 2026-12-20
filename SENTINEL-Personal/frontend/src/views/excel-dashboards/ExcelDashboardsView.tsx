import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch, getEnv } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { KpiStrip } from "../../shared/KpiStrip";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { useBootstrap } from "../../shell/useBootstrap";
import { ChartCard, type ExcelChartPayload } from "./ChartCard";
import { inputStyle } from "../../shared/styles";
import { formatTime } from "../../shared/time";

interface ExcelAppSummary {
  app: string;
  name?: string;
  updated_at?: string | null;
  charts?: string[];
  status?: string;
  progress_rows?: number;
  error?: string | null;
}

interface ExcelDashListResp {
  apps?: ExcelAppSummary[];
  unknown_files?: string[];
  max_upload_mb?: number;
}

interface ExcelDashDetailResp {
  app: string;
  status?: string;
  progress_rows?: number;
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
  const pollTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (pollTimerRef.current !== null) {
        window.clearTimeout(pollTimerRef.current);
      }
    };
  }, []);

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

  function readCookie(name: string): string | undefined {
    const match = document.cookie
      .split(";")
      .map((c) => c.trim())
      .find((c) => c.startsWith(`${name}=`));
    return match ? decodeURIComponent(match.slice(name.length + 1)) : undefined;
  }

  function formatMb(bytes: number): string {
    return (bytes / (1024 * 1024)).toFixed(bytes >= 1024 * 1024 ? 1 : 2);
  }

  function pollStatus(appSlug: string) {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
    }
    const tick = async () => {
      try {
        const r = await apiFetch(`/api/excel-dashboards/${encodeURIComponent(appSlug)}/status`);
        if (!r.ok) {
          setUploadMsg(await readApiError(r));
          setUploading(false);
          return;
        }
        const st = (await r.json()) as { status: string; progress_rows?: number; error?: string | null };
        if (st.status === "processing") {
          const rowsFmt = (st.progress_rows ?? 0).toLocaleString("en-US");
          setUploadMsg(`Processing ${rowsFmt} rows...`);
          pollTimerRef.current = window.setTimeout(() => void tick(), 3000);
          return;
        }
        setUploading(false);
        if (st.status === "error") {
          setUploadMsg(st.error || "Failed to process Excel workbook.");
          detailApi.reload();
          return;
        }
        const rowsFmt = (st.progress_rows ?? 0).toLocaleString("en-US");
        setUploadMsg(`Uploaded ${appSlug} (${rowsFmt} rows ready).`);
        listApi.reload();
        statsApi.reload();
        detailApi.reload();
        updateParam("app", appSlug);
      } catch (err) {
        setUploading(false);
        setUploadMsg(err instanceof Error ? err.message : "Status check failed");
      }
    };
    void tick();
  }

  function handleUpload(file: File) {
    const maxMb = listApi.data?.max_upload_mb ?? 500;
    const sizeMb = formatMb(file.size);
    if (file.size > maxMb * 1024 * 1024) {
      setUploadMsg(`Selected ${file.name} (${sizeMb} MB) exceeds the ${maxMb} MB limit.`);
      return;
    }

    setUploading(true);
    setUploadMsg(`Uploading ${file.name} (${sizeMb} MB)... 0%`);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/excel-dashboards/upload?filename=${encodeURIComponent(file.name)}`, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    const env = getEnv();
    if (env) xhr.setRequestHeader("X-Sentinel-Env", env);
    const csrf = readCookie("sentinel_csrf");
    if (csrf) xhr.setRequestHeader("X-CSRF-Token", csrf);

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
        setUploadMsg(`Uploading ${file.name} (${sizeMb} MB)... ${pct}%`);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const res = JSON.parse(xhr.responseText) as { app: string; status?: string; charts?: number; rows?: number };
          if (xhr.status === 202 || res.status === "processing") {
            setUploadMsg("Processing 0 rows...");
            pollStatus(res.app);
            return;
          }
          setUploading(false);
          setUploadMsg(`Uploaded ${res.app}.xlsx (${res.charts ?? 0} charts, ${(res.rows ?? 0).toLocaleString("en-US")} rows).`);
          listApi.reload();
          statsApi.reload();
          detailApi.reload();
          updateParam("app", res.app);
        } catch {
          setUploading(false);
          setUploadMsg("Upload succeeded, but response could not be parsed.");
        }
      } else {
        setUploading(false);
        if (xhr.status === 401) window.dispatchEvent(new CustomEvent("sentinel:auth-required"));
        try {
          const body = JSON.parse(xhr.responseText) as { detail?: string };
          setUploadMsg(body.detail || `Upload failed (HTTP ${xhr.status})`);
        } catch {
          setUploadMsg(`Upload failed (HTTP ${xhr.status})`);
        }
      }
    };

    xhr.onerror = () => {
      setUploading(false);
      setUploadMsg("Network error during upload.");
    };

    xhr.send(file);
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
            {uploading ? "Uploading..." : "Upload .xlsx / .csv"}
            <input
              type="file"
              accept=".xlsx,.csv"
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
              { label: "Apps with Excel data", value: stats.total_apps.toLocaleString() },
              { label: "Total charts", value: stats.total_charts.toLocaleString() },
              { label: "Total rows", value: stats.total_rows.toLocaleString() },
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
              {
                key: "chart_count",
                label: "Charts",
                render: (row) => Number(row.chart_count ?? 0).toLocaleString(),
              },
              {
                key: "row_count",
                label: "Rows",
                render: (row) => Number(row.row_count ?? 0).toLocaleString(),
              },
              {
                key: "fields",
                label: "Visible fields",
                render: (row) => (Array.isArray(row.fields) && row.fields.length > 0 ? row.fields.join(", ") : "—"),
              },
              {
                key: "updated_at",
                label: "Updated",
                render: (row) => (row.updated_at ? formatTime(String(row.updated_at), "short") : "—"),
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
