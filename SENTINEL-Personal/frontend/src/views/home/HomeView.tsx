import { LIVE_TILE_REFRESH_MS } from "../../api/queryClient";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ColumnsChart } from "../../shared/ConsolePrimitives";
import { DataTable } from "../../shared/DataTable";
import { KpiStrip, type KpiCardItem } from "../../shared/KpiStrip";
import { MiniSparkline } from "../../shared/MiniSparkline";
import { Skeleton } from "../../shared/Skeleton";
import { StatTile } from "../../shared/StatTile";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { RISKS_PATH, RiskList, type RisksResponse } from "../correlation/RiskList";
import { useHealth } from "./useHealth";

const SEVERITY_RANK: Record<HealthStatus, number> = {
  critical: 4,
  no_data: 3,
  warning: 2,
  maintenance: 1,
  healthy: 0,
  disabled: -1,
};

interface EstateNodeGroup {
  id: string;
  name: string;
  expected: number;
  online: number | null;
  status: string;
}

interface EstateApp {
  app: string;
  name: string;
  category: string | null;
  regions: string[];
  status: HealthStatus;
  components: Record<string, number>;
  node_groups: EstateNodeGroup[];
  open_problems: number;
  next_expiry_days: number | null;
}

interface EstateData {
  totals: {
    apps: number;
    servers: number;
    agents_online: number;
    agents_expected: number;
    problems_by_priority: Record<string, number>;
  };
  apps: EstateApp[];
}

export function HomeView() {
  const { data, error, loading, degraded } = useHealth();
  const estateApi = useApi<EstateData>("/api/estate", { refetchInterval: LIVE_TILE_REFRESH_MS });
  const anomApi = useApi<{ anomalies?: Array<{ id: string; app: string; signal: string; entity: string; confidence: string; peak_score: number; message: string }> }>("/api/anomalies?status=open");
  const estate = estateApi.data && estateApi.data.totals && Array.isArray(estateApi.data.apps) ? estateApi.data : null;
  const [regionFilter, setRegionFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  if (error && !data && !estate) {
    return <div role="alert" style={{ color: "var(--crit)" }}>{error}</div>;
  }

  const normalizedApps: EstateApp[] = estate
    ? estate.apps
    : (data?.apps ?? []).map((a) => ({
        app: a.app_id,
        name: a.app_id,
        category: null,
        regions: [],
        status: a.status,
        components: a.counts,
        node_groups: [],
        open_problems: 0,
        next_expiry_days: null,
      }));

  const categories = Array.from(new Set(normalizedApps.map((a) => a.category).filter((c): c is string => Boolean(c)))).sort();

  const filteredApps = normalizedApps.filter((a) => {
    if (regionFilter !== "all" && !a.regions.includes(regionFilter)) return false;
    if (categoryFilter !== "all" && a.category !== categoryFilter) return false;
    return true;
  });

  const sortedApps = [...filteredApps].sort(
    (a, b) => (SEVERITY_RANK[b.status] ?? 0) - (SEVERITY_RANK[a.status] ?? 0) || a.app.localeCompare(b.app)
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {degraded && (
        <div
          role="status"
          style={{
            padding: "10px 14px",
            borderRadius: 6,
            border: "1px solid var(--warn)",
            background: "var(--panel)",
            color: "var(--warn)",
            fontSize: 13,
            fontWeight: 600,
          }}
        >
          Metrics store unreachable. Health shown as no data.
        </div>
      )}

      <div
        data-testid="estate-totals"
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
          gap: 10,
        }}
      >
        <StatTile label="Applications" value={estate ? estate.totals.apps : null} loading={estateApi.loading && !estate} />
        <StatTile label="Servers" value={estate ? estate.totals.servers : null} loading={estateApi.loading && !estate} />
        <StatTile
          label="Agents online"
          value={estate ? `${estate.totals.agents_online} / ${estate.totals.agents_expected}` : null}
          loading={estateApi.loading && !estate}
        />
        <StatTile
          label="Open problems"
          value={
            estate
              ? `P1: ${estate.totals.problems_by_priority.P1 ?? 0} · P2: ${estate.totals.problems_by_priority.P2 ?? 0}`
              : null
          }
          loading={estateApi.loading && !estate}
        />
      </div>

      <section>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, gap: 10, flexWrap: "wrap" }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Applications</h2>
          <div style={{ display: "flex", gap: 8 }}>
            <select
              aria-label="Filter by region"
              value={regionFilter}
              onChange={(e) => setRegionFilter(e.target.value)}
              style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
            >
              <option value="all">All regions</option>
              <option value="emea">EMEA</option>
              <option value="apac">APAC</option>
              <option value="amer">AMER</option>
            </select>
            {categories.length > 0 && (
              <select
                aria-label="Filter by category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
              >
                <option value="all">All categories</option>
                {categories.map((cat) => (
                  <option key={cat} value={cat}>{cat}</option>
                ))}
              </select>
            )}
          </div>
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
            gap: 12,
          }}
        >
          {!estate && loading
            ? Array.from({ length: 4 }, (_, i) => <Skeleton key={`sk-${i}`} width="100%" height={96} radius={8} />)
            : sortedApps.map((app) => (
            <Link
              to={`/apps/${app.app}`}
              key={app.app}
              data-testid="app-tile"
              data-app={app.app}
              aria-label={`Open ${app.name}`}
              style={{
                color: "inherit",
                textDecoration: "none",
                background: "var(--panel)",
                border: "1px solid var(--line)",
                borderRadius: 8,
                padding: 14,
                display: "flex",
                flexDirection: "column",
                gap: 8,
                opacity: app.status === "disabled" ? 0.6 : 1,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontSize: 15 }}>{app.name}</strong>
                <StatusPill status={app.status} />
              </div>
              <div style={{ fontSize: 12, color: "var(--muted)", display: "flex", gap: 10, flexWrap: "wrap" }}>
                <span>OK: {app.components.healthy ?? 0}</span>
                <span>Warn: {app.components.warning ?? 0}</span>
                <span>Crit: {app.components.critical ?? 0}</span>
                <span>No data: {app.components.no_data ?? 0}</span>
              </div>
              {app.node_groups.length > 0 && (
                <div style={{ fontSize: 11, color: "var(--muted)" }}>
                  {app.node_groups.slice(0, 2).map((g) => (g.status === "disabled" ? `${g.id}: off` : `${g.id}: ${g.online ?? "?"}/${g.expected}`)).join(" · ")}
                </div>
              )}
            </Link>
          ))}
        </div>
      </section>

      <section>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Abnormal now</h2>
          <Link to="/anomalies" style={{ fontSize: 12, color: "var(--brand)" }}>View all</Link>
        </div>
        {(anomApi.data?.anomalies ?? []).length === 0 ? (
          <div style={{ color: "var(--muted)", fontSize: 13 }}>No open anomalies.</div>
        ) : (
          <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, overflow: "hidden" }}>
            {[...(anomApi.data?.anomalies ?? [])]
              .sort((a, b) => {
                const r: Record<string, number> = { high: 3, medium: 2, low: 1 };
                return (r[b.confidence] ?? 0) - (r[a.confidence] ?? 0) || b.peak_score - a.peak_score;
              })
              .slice(0, 8)
              .map((a) => (
                <Link
                  key={a.id}
                  to="/anomalies"
                  style={{
                    color: "inherit",
                    textDecoration: "none",
                    display: "flex",
                    justifyContent: "space-between",
                    padding: "8px 12px",
                    borderBottom: "1px solid var(--line)",
                    fontSize: 13,
                  }}
                >
                  <span>
                    <strong>{a.app}</strong> · {a.signal} ({a.entity})
                  </span>
                  <span style={{ color: "var(--muted)" }}>{a.confidence} · {a.message}</span>
                </Link>
              ))}
          </div>
        )}
      </section>

      <RisksTile />
      <ConsoleOverviewSection />

      <section>
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Issues</h2>
        {loading && !data ? (
          <Skeleton width="100%" height={60} radius={8} />
        ) : !data || data.issues.length === 0 ? (
          <div style={{ color: "var(--muted)", fontSize: 13 }}>No active issues.</div>
        ) : (
          <div
            style={{
              background: "var(--panel)",
              border: "1px solid var(--line)",
              borderRadius: 8,
              overflow: "hidden",
            }}
          >
            {data.issues.map((issue) => (
              <Link
                to={`/apps/${issue.component_id.split("/")[0]}/${issue.component_id.split("/").slice(1).join("/")}`}
                key={issue.component_id}
                style={{
                  color: "inherit",
                  textDecoration: "none",
                  display: "flex",
                  justifyContent: "space-between",
                  padding: "10px 14px",
                  borderBottom: "1px solid var(--line)",
                  fontSize: 13,
                }}
              >
                <span>{issue.component_id}</span>
                <span style={{ color: "var(--muted)" }}>{issue.reason ?? issue.status}</span>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

/** Home: the five worst things that may break next (full list on Correlation > At risk). */
function RisksTile() {
  const risks = useApi<RisksResponse>(RISKS_PATH);
  return (
    <Tile
      title="What may break next"
      state={risks}
      minHeight={80}
      sources={["host_agents", "packs", "servicenow", "avi_members"]}
      empty="Nothing is close to breaking"
      isEmpty={(d) => !(d.items ?? []).length}
    >
      {(d) => <RiskList items={d.items ?? []} limit={5} />}
    </Tile>
  );
}

interface ConsoleOverviewPayload {
  kpis?: KpiCardItem[];
  chain?: Array<{ name: string; sub: string; p95: string }>;
  groups?: Array<{
    title: string;
    apps: Array<{
      id: string;
      name: string;
      scope: string;
      state: HealthStatus;
      metric: { value: string; label: string };
      k1: { label: string; value: string };
      k2: { label: string; value: string };
      trend: number[];
    }>;
  }>;
  chart?: { builds?: number[]; queue_wait_min?: number[] };
  region_health?: Array<{ region: string; healthy: number; warning: number; critical: number }>;
}

function ConsoleOverviewSection() {
  const api = useApi<ConsoleOverviewPayload>("/api/infra/console-overview", { refetchInterval: LIVE_TILE_REFRESH_MS });
  const d = api.data;
  if (!d || (!d.kpis?.length && !d.groups?.length)) return null;

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <h3 style={{ margin: "4px 0 0", fontSize: 16 }}>Platform overview</h3>
      {d.kpis && d.kpis.length > 0 && <KpiStrip items={d.kpis} />}

      {d.chain && d.chain.length > 0 && (
        <div className="kpi-card" style={{ borderTop: "3px solid var(--brand)" }}>
          <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 8 }}>Delivery path (latest hop metrics)</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            {d.chain.map((step, i) => (
              <div key={step.name} style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                <div className="well-inset" style={{ padding: "6px 12px" }}>
                  <div style={{ fontSize: 12, fontWeight: 700 }}>{step.name}</div>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>{step.sub} · {step.p95}</div>
                </div>
                {i < (d.chain?.length ?? 0) - 1 && <span style={{ color: "var(--muted)" }}>→</span>}
              </div>
            ))}
          </div>
        </div>
      )}

      {(d.groups ?? []).map((g) => (
        <div key={g.title} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: "var(--muted)" }}>{g.title}</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 10 }}>
            {g.apps.map((a) => (
              <Link
                key={a.id}
                to={`/apps/${a.id}`}
                className="kpi-card"
                style={{
                  textDecoration: "none",
                  color: "inherit",
                  borderTop: `3px solid ${
                    a.state === "critical" ? "var(--crit)" : a.state === "warning" ? "var(--warn)" : a.state === "healthy" ? "var(--ok)" : "var(--line)"
                  }`,
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                  <span style={{ fontWeight: 600, fontSize: 13 }}>{a.name}</span>
                  <StatusPill status={a.state} />
                </div>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>{a.scope}</div>
                <div style={{ fontSize: 16, fontWeight: 700 }}>
                  {a.metric.value} <span style={{ fontSize: 11, fontWeight: 400, color: "var(--muted)" }}>{a.metric.label}</span>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, color: "var(--muted)" }}>
                  <span>{a.k1.label}: {a.k1.value}</span>
                  <span>{a.k2.label}: {a.k2.value}</span>
                </div>
                <MiniSparkline
                  values={a.trend}
                  width={180}
                  height={28}
                  color={a.state === "critical" ? "var(--crit)" : a.state === "warning" ? "var(--warn)" : "var(--brand)"}
                />
              </Link>
            ))}
          </div>
        </div>
      ))}

      {((d.chart?.builds?.length ?? 0) > 0 || (d.chart?.queue_wait_min?.length ?? 0) > 0) && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 12 }}>
          <div className="kpi-card">
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>Busy executors (1h)</div>
            <ColumnsChart values={d.chart?.builds ?? []} height={100} />
          </div>
          <div className="kpi-card">
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>Queue wait p95 (min)</div>
            <MiniSparkline values={d.chart?.queue_wait_min ?? []} width={320} height={100} color="var(--warn)" />
          </div>
        </div>
      )}

      {(d.region_health?.length ?? 0) > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
          {d.region_health?.map((r) => (
            <div key={r.region} className="kpi-card">
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>{r.region} Region</div>
              <div style={{ fontSize: 12, color: "var(--muted)" }}>
                Healthy: <strong>{r.healthy}</strong> · Warn: <strong>{r.warning}</strong> · Crit: <strong>{r.critical}</strong>
              </div>
            </div>
          ))}
        </div>
      )}

      {(d.groups?.length ?? 0) > 0 && (
        <div className="kpi-card" style={{ borderTop: "3px solid var(--brand)", display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Product Scorecard</div>
          <DataTable
            rows={(d.groups ?? []).flatMap((g) =>
              g.apps.map((a) => ({
                id: a.id,
                name: a.name,
                region: a.scope,
                state: a.state,
                metric: `${a.metric.value} (${a.metric.label})`,
                components: a.k1.value,
                owner: a.k2.value,
              }))
            )}
            columns={[
              { key: "name", label: "Product", render: (r) => <Link to={`/apps/${r.id}`} style={{ color: "var(--brand)", fontWeight: 600 }}>{String(r.name)}</Link> },
              { key: "region", label: "Region" },
              { key: "state", label: "Status", render: (r) => <StatusPill status={r.state as HealthStatus} /> },
              { key: "metric", label: "Latency / Metric" },
              { key: "components", label: "Components" },
              { key: "owner", label: "Owner" },
            ]}
          />
        </div>
      )}
    </section>
  );
}
