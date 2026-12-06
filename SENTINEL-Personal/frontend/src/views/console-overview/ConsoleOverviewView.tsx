import { LIVE_TILE_REFRESH_MS } from "../../api/queryClient";
import { Link } from "react-router-dom";
import { ChartWithBreakdown } from "../../shared/ChartWithBreakdown";
import { CellGrid } from "../../shared/ConsolePrimitives";
import { KpiStrip, type KpiCardItem, type KpiTone } from "../../shared/KpiStrip";
import { MiniSparkline } from "../../shared/MiniSparkline";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import type { SeriesData } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface ConsoleAppItem {
  id: string;
  name: string;
  scope: string;
  state: HealthStatus;
  metric: { value: string; label: string };
  k1: { label: string; value: string };
  k2: { label: string; value: string };
  trend: number[];
}

interface ConsoleOverviewPayload {
  env: string;
  unavailable?: boolean;
  kpis: KpiCardItem[];
  chain: Array<{ name: string; sub: string; p95: string }>;
  groups: Array<{ title: string; apps: ConsoleAppItem[] }>;
  chart: { builds: number[]; queue_wait_min: number[] };
  region_health: Array<{ region: string; healthy: number; warning: number; critical: number }>;
}

function toSeries(label: string, values: number[]): SeriesData {
  const nowSec = Math.floor(Date.now() / 1000);
  const step = 300;
  return {
    label,
    points: values.map((v, i) => [nowSec - (values.length - 1 - i) * step, v]),
  };
}

/** Platform-wide Console overview using /api/infra/console-overview. */
export function ConsoleOverviewView() {
  const { data, error, loading, degraded } = useApi<ConsoleOverviewPayload>("/api/infra/console-overview", { refetchInterval: LIVE_TILE_REFRESH_MS });

  const builds = data?.chart?.builds ?? [];
  const wait = data?.chart?.queue_wait_min ?? [];
  const series: SeriesData[] = [
    ...(builds.length > 0 ? [toSeries("Busy executors", builds)] : []),
    ...(wait.length > 0 ? [toSeries("Queue wait (min)", wait)] : []),
  ];

  const regions = data?.region_health ?? [];
  const totalHealthy = regions.reduce((a, r) => a + r.healthy, 0);
  const totalWarn = regions.reduce((a, r) => a + r.warning, 0);
  const totalCrit = regions.reduce((a, r) => a + r.critical, 0);

  const regionCells = regions.map((r) => {
    const tone: KpiTone = r.critical > 0 ? "crit" : r.warning > 0 ? "warn" : "ok";
    return {
      name: `${r.region} (${r.healthy} ok / ${r.warning} warn / ${r.critical} crit)`,
      tone,
      note: `${r.region}: ${r.healthy} healthy, ${r.warning} warning, ${r.critical} critical`,
    };
  });

  return (
    <ViewFrame
      title="Console overview"
      loading={loading && !data}
      error={error}
      degraded={degraded || data?.unavailable}
      degradedWhat="metrics store"
    >
      {data?.kpis && data.kpis.length > 0 && <KpiStrip items={data.kpis} />}

      {data && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ fontSize: 13, fontWeight: 700 }}>CI/CD throughput &amp; regional health</div>
          <ChartWithBreakdown
            series={series}
            height={180}
            breakdownTitle="Regional health"
            slices={[
              { label: "Healthy", value: totalHealthy, color: "var(--ok)", to: "/apps?status=healthy" },
              { label: "Warning", value: totalWarn, color: "var(--warn)", to: "/apps?status=warning" },
              { label: "Critical", value: totalCrit, color: "var(--crit)", to: "/apps?status=critical" },
            ]}
          />
          {regionCells.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)" }}>
                Region grid ({regions.map((r) => r.region).join(", ")})
              </div>
              <CellGrid cells={regionCells} columns={Math.min(8, Math.max(2, regionCells.length))} />
            </div>
          )}
        </div>
      )}

      {data?.chain && data.chain.length > 0 && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700 }}>Delivery chain</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
            {data.chain.map((step) => (
              <div key={step.name} className="well-inset" style={{ padding: "8px 10px" }}>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>{step.sub}</div>
                <div style={{ fontSize: 13, fontWeight: 700 }}>{step.name}</div>
                <div style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}>{step.p95}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {data?.groups?.map((g) => (
        <div key={g.title} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700 }}>{g.title}</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: 10 }}>
            {g.apps.map((a) => (
              <Link key={a.id} to={`/apps/${a.id}`} className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <span style={{ fontWeight: 700, fontSize: 14 }}>{a.name}</span>
                  <StatusPill status={a.state} />
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <div>
                    <div style={{ fontSize: 16, fontWeight: 700 }}>{a.metric.value}</div>
                    <div style={{ fontSize: 11, color: "var(--muted)" }}>{a.metric.label}</div>
                  </div>
                  <MiniSparkline values={a.trend} width={88} height={26} />
                </div>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>
                  {a.k1.label}: {a.k1.value} · {a.k2.value}
                </div>
              </Link>
            ))}
          </div>
        </div>
      ))}
    </ViewFrame>
  );
}
