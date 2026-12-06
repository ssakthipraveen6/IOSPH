import { LIVE_TILE_REFRESH_MS } from "../../api/queryClient";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChartWithBreakdown } from "../../shared/ChartWithBreakdown";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { TimeSeries, type SeriesData } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface OsSummary {
  total: number;
  up: number;
  avg_cpu_pct: number | null;
  avg_mem_pct: number | null;
  avg_disk_pct: number | null;
}

interface InfraHostRow extends Record<string, unknown> {
  host: string;
  os: "linux" | "windows";
  up: boolean | null;
  cpu_pct: number | null;
  mem_pct: number | null;
  disk_pct: number | null;
  status: HealthStatus;
}

interface InfraOverviewPayload {
  unavailable?: boolean;
  linux: OsSummary;
  windows: OsSummary;
  databases: { total: number; total_backends: number; avg_cache_hit_ratio: number | null };
  kubernetes: { pods_running: number; pods_non_running: number };
  avi_vips: { total: number; up: number; avg_response_ms: number | null };
  nas: { total: number; up: number; avg_used_pct: number | null };
  hosts: InfraHostRow[];
  timeseries?: { cpu?: SeriesData[]; memory?: SeriesData[] };
}

function extractValues(series: SeriesData[]): number[] {
  const pts = series[0]?.points ?? [];
  return pts.map((p) => p[1]).filter((v): v is number => v !== null);
}

/** Consolidated infrastructure health view across Linux, Windows, DBs, K8s, Avi VIPs and NAS. */
export function InfraHealthView() {
  const { data, error, loading } = useApi<InfraOverviewPayload>("/api/infra/overview", { refetchInterval: LIVE_TILE_REFRESH_MS });
  const [osFilter, setOsFilter] = useState<"all" | "linux" | "windows">("all");
  const navigate = useNavigate();

  const hosts = (data?.hosts ?? []).filter((h) => osFilter === "all" || h.os === osFilter);
  const cpuSeries = data?.timeseries?.cpu ?? [];
  const memSeries = data?.timeseries?.memory ?? [];
  const cpuTrend = extractValues(cpuSeries);
  const memTrend = extractValues(memSeries);

  const healthyHosts = (data?.hosts ?? []).filter((h) => h.status === "healthy").length;
  const warnHosts = (data?.hosts ?? []).filter((h) => h.status === "warning").length;
  const critHosts = (data?.hosts ?? []).filter((h) => h.status === "critical").length;
  const silentHosts = (data?.hosts ?? []).filter((h) => h.status === "no_data").length;

  return (
    <ViewFrame title="Infrastructure health" loading={loading && !data} error={error}>
      {data?.unavailable && (
        <div
          role="status"
          style={{
            padding: "8px 12px",
            borderRadius: 6,
            background: "var(--panel)",
            border: "1px solid var(--warn)",
            color: "var(--warn)",
            fontSize: 13,
          }}
        >
          Metrics store unreachable — showing inventory counts only.
        </div>
      )}

      {data && (
        <KpiStrip
          items={[
            {
              label: "Linux hosts",
              value: `${data.linux.up}/${data.linux.total} up`,
              sublabel: `CPU ${data.linux.avg_cpu_pct ?? "—"}% · Mem ${data.linux.avg_mem_pct ?? "—"}%`,
              tone: data.linux.up < data.linux.total ? "warn" : "ok",
              trend: cpuTrend,
              to: "/hosts?os=linux",
            },
            {
              label: "Windows hosts",
              value: `${data.windows.up}/${data.windows.total} up`,
              sublabel: `CPU ${data.windows.avg_cpu_pct ?? "—"}% · Mem ${data.windows.avg_mem_pct ?? "—"}%`,
              tone: data.windows.up < data.windows.total ? "warn" : "ok",
              trend: memTrend,
              to: "/hosts?os=windows",
            },
            {
              label: "Databases",
              value: `${data.databases.total} instances`,
              sublabel: `Backends ${data.databases.total_backends} · Cache ${data.databases.avg_cache_hit_ratio ?? "—"}%`,
              tone: "brand",
              to: "/databases",
            },
            {
              label: "Kubernetes",
              value: `${data.kubernetes.pods_running} running`,
              sublabel: `Non-running: ${data.kubernetes.pods_non_running}`,
              tone: data.kubernetes.pods_non_running > 0 ? "warn" : "ok",
              to: "/kubernetes",
            },
            {
              label: "Avi VIPs",
              value: `${data.avi_vips.up}/${data.avi_vips.total} up`,
              sublabel: `Avg response: ${data.avi_vips.avg_response_ms ?? "—"} ms`,
              tone: data.avi_vips.up < data.avi_vips.total ? "crit" : "ok",
              to: "/network-edge",
            },
            {
              label: "NAS storage",
              value: `${data.nas.up}/${data.nas.total} online`,
              sublabel: `Avg used: ${data.nas.avg_used_pct ?? "—"}%`,
              tone: data.nas.up < data.nas.total ? "warn" : "ok",
              to: "/storage",
            },
          ]}
        />
      )}

      <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, fontWeight: 600 }}>
          <span>Host CPU utilization (1h) &amp; fleet health</span>
          <button
            type="button"
            onClick={() => navigate("/metrics")}
            style={{ background: "none", border: "none", color: "var(--brand)", cursor: "pointer", fontSize: 12, fontWeight: 600 }}
          >
            Deep analysis →
          </button>
        </div>
        <ChartWithBreakdown
          series={cpuSeries}
          unit="%"
          height={175}
          breakdownTitle="Host status breakdown"
          slices={[
            { label: "Healthy", value: healthyHosts, color: "var(--ok)", to: "/hosts" },
            { label: "Warning", value: warnHosts, color: "var(--warn)", to: "/hosts?show=hot" },
            { label: "Critical", value: critHosts, color: "var(--crit)", to: "/hosts?show=down" },
            { label: "No data", value: silentHosts, color: "var(--nodata)", to: "/hosts?show=silent" },
          ]}
        />
      </div>

      <div
        className="kpi-card"
        onClick={() => navigate("/metrics")}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => e.key === "Enter" && navigate("/metrics")}
        style={{ cursor: "pointer", display: "flex", flexDirection: "column", gap: 6 }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, fontWeight: 600 }}>
          <span>Host memory utilization (1h)</span>
          <span style={{ color: "var(--muted)", fontWeight: 400 }}>Deep analysis →</span>
        </div>
        <TimeSeries series={memSeries} unit="%" height={150} />
      </div>

      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <span style={{ fontSize: 13, color: "var(--muted)" }}>OS filter:</span>
        {(["all", "linux", "windows"] as const).map((k) => (
          <button
            key={k}
            type="button"
            onClick={() => setOsFilter(k)}
            style={{
              padding: "4px 10px",
              borderRadius: 6,
              border: "1px solid var(--line)",
              background: osFilter === k ? "var(--accent)" : "var(--panel)",
              color: osFilter === k ? "#fff" : "var(--text)",
              cursor: "pointer",
              fontSize: 12,
              textTransform: "capitalize",
            }}
          >
            {k}
          </button>
        ))}
      </div>

      <DataTable
        rows={hosts}
        loading={loading}
        columns={[
          { key: "host", label: "Host", render: (r) => <EntityLink kind="host" id={r.host} /> },
          { key: "os", label: "OS", render: (r) => r.os.toUpperCase() },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
          { key: "cpu_pct", label: "CPU %", render: (r) => (r.cpu_pct !== null ? `${r.cpu_pct}%` : "—") },
          { key: "mem_pct", label: "Mem %", render: (r) => (r.mem_pct !== null ? `${r.mem_pct}%` : "—") },
          { key: "disk_pct", label: "Disk %", render: (r) => (r.disk_pct !== null ? `${r.disk_pct}%` : "—") },
        ]}
      />
    </ViewFrame>
  );
}
