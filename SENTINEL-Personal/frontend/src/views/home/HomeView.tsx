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
import { Term } from "../../shared/Term";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { RISKS_PATH, RiskList, type RisksResponse } from "../correlation/RiskList";
import { useBootstrap } from "../../shell/useBootstrap";
import { useHealth } from "./useHealth";

const SEVERITY_RANK: Record<HealthStatus, number> = {
  critical: 6,
  unreachable: 5,
  stale: 4,
  degraded: 3,
  warning: 3,
  unknown: 2,
  no_data: 2,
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
  const boot = useBootstrap();
  const estateApi = useApi<EstateData>("/api/estate", { refetchInterval: LIVE_TILE_REFRESH_MS });
  const journeysApi = useApi<{ journeys?: Array<{ app: string; name: string; status: HealthStatus; p95_ms?: number | null; last_run?: string | null }> }>("/api/journeys");
  const graphApi = useApi<{
    generated_at?: string;
    spof_threshold?: number;
    shared?: Array<{ id: string; label: string; kind: string; status: HealthStatus; app_count: number }>;
  }>("/api/estate/graph");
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
        <StatTile label="Applications" value={estate ? estate.totals.apps : null} loading={estateApi.loading && !estate} to="/apps" />
        <StatTile label="Servers" value={estate ? estate.totals.servers : null} loading={estateApi.loading && !estate} to="/hosts" />
        <AgentsTile
          online={estate?.totals.agents_online}
          expected={estate?.totals.agents_expected}
          loading={estateApi.loading && !estate}
          warnPct={boot.data?.agents_warn_pct ?? 95}
          critPct={boot.data?.agents_crit_pct ?? 90}
        />
        <ProblemsTile byPriority={estate?.totals.problems_by_priority} loading={estateApi.loading && !estate} />
      </div>

      {journeysApi.data?.journeys && journeysApi.data.journeys.length > 0 && (
        <div data-testid="golden-path-strip" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
          {journeysApi.data.journeys.slice(0, 5).map((j) => (
            <Link
              key={`${j.app}-${j.name}`}
              to={`/apps/${encodeURIComponent(j.app)}?tab=map`}
              style={{ textDecoration: "none", color: "inherit", border: "1px solid var(--line)", borderRadius: 8, padding: "8px 10px", background: "var(--panel)", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}
            >
              <div>
                <div style={{ fontWeight: 700, fontSize: 12.5 }}>{j.app}: {j.name}</div>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>{j.p95_ms != null ? `P95 ${Math.round(j.p95_ms)}ms` : "Golden journey"}</div>
              </div>
              <StatusPill status={j.status || "no_data"} />
            </Link>
          ))}
        </div>
      )}

      <div data-testid="home-now" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 16, alignItems: "start" }}>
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

      <RisksTile />

      {(() => {
        const spofThreshold = graphApi.data?.spof_threshold ?? 5;
        const spofs = (graphApi.data?.shared ?? [])
          .filter((s) => s.app_count >= spofThreshold)
          .sort((a, b) => b.app_count - a.app_count);
        if (spofs.length === 0) return null;
        return (
          <div data-testid="spof-panel" style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 12, background: "var(--panel)" }}>
            <div style={{ fontSize: 12, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)", marginBottom: 8 }}>
              Shared infrastructure (<Term term="SPOF">SPOFs</Term> used by {spofThreshold} or more apps)
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 8 }}>
              {spofs.slice(0, 6).map((s) => (
                <div key={s.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "6px 8px", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <div>
                    <div style={{ fontWeight: 600, fontSize: 12 }}>{s.label}</div>
                    <div style={{ fontSize: 11, color: "var(--muted)" }}>{s.app_count} apps · {s.kind}</div>
                  </div>
                  <StatusPill status={s.status} />
                </div>
              ))}
            </div>
          </div>
        );
      })()}

      <ConsoleOverviewSection />
    </div>
  );
}

/** Home: the five worst things that may break next (full list on Problems > Full-width map > At risk). */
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
  chain?: Array<{ name: string; sub: string; p95: string; app?: string; status?: HealthStatus }>;
  /** Set when the chain comes from inventory/golden-path.yaml (ordered, with live status). */
  chain_name?: string | null;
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
  if (!d || (!d.kpis?.length && !d.groups?.length && !d.chain?.length)) return null;

  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <h3 style={{ margin: "4px 0 0", fontSize: 16 }}>Platform overview</h3>
      {d.kpis && d.kpis.length > 0 && <KpiStrip items={d.kpis} />}

      {d.chain && d.chain.length > 0 && (
        <div className="kpi-card" data-testid="golden-path-order" style={{ borderTop: "3px solid var(--brand)" }}>
          <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 8 }}>
            {d.chain_name ? `Golden path: ${d.chain_name}` : "Delivery path (latest hop metrics)"}
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            {d.chain.map((step, i) => {
              const box = (
                <div className="well-inset" style={{ padding: "6px 12px", display: "flex", gap: 8, alignItems: "center" }}>
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 700 }}>{step.name}</div>
                    <div style={{ fontSize: 11, color: "var(--muted)" }}>{step.status ? step.sub : `${step.sub} · ${step.p95}`}</div>
                  </div>
                  {step.status && <StatusPill status={step.status} />}
                </div>
              );
              return (
                <div key={`${step.name}-${i}`} style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  {step.app ? (
                    <Link to={`/apps/${encodeURIComponent(step.app)}?tab=map`} style={{ textDecoration: "none", color: "inherit" }}>
                      {box}
                    </Link>
                  ) : (
                    box
                  )}
                  {i < (d.chain?.length ?? 0) - 1 && <span style={{ color: "var(--muted)" }}>→</span>}
                </div>
              );
            })}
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

/** Tone for the agents tile: amber below warnPct, red below critPct (settings keys). */
function agentsTone(pct: number | null, warnPct: number, critPct: number): "ok" | "warn" | "crit" | undefined {
  if (pct === null) return undefined;
  if (pct < critPct) return "crit";
  if (pct < warnPct) return "warn";
  return "ok";
}

function AgentsTile({
  online,
  expected,
  loading,
  warnPct,
  critPct,
}: {
  online: number | undefined;
  expected: number | undefined;
  loading: boolean;
  warnPct: number;
  critPct: number;
}) {
  const pct = online !== undefined && expected ? Math.floor((online / expected) * 100) : null;
  return (
    <StatTile
      label="Agents online"
      value={pct === null ? (expected === 0 ? "None expected" : null) : `${pct}%`}
      hint={online !== undefined && expected ? `${online} of ${expected}` : undefined}
      tone={agentsTone(pct, warnPct, critPct)}
      loading={loading}
      to="/collectors?state=silent"
    />
  );
}

function ProblemsTile({ byPriority, loading }: { byPriority: Record<string, number> | undefined; loading: boolean }) {
  const p1 = byPriority?.P1 ?? 0;
  const p2 = byPriority?.P2 ?? 0;
  const badge = (prio: "P1" | "P2", n: number, crit: boolean) => (
    <Link
      to={`/problems?priority=${prio}`}
      data-testid={`problems-${prio}`}
      title={`Open ${prio} problems`}
      style={{
        textDecoration: "none",
        padding: "2px 10px",
        borderRadius: 12,
        fontWeight: 700,
        fontSize: 15,
        border: `1px solid ${crit ? "var(--crit)" : "var(--line)"}`,
        color: crit ? "var(--crit)" : "var(--text)",
      }}
    >
      {prio}: {n}
    </Link>
  );
  return (
    <div
      style={{
        background: "var(--panel)",
        border: "1px solid var(--line)",
        borderLeft: p1 > 0 ? "3px solid var(--crit)" : "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
      }}
    >
      <div style={{ fontSize: 12, color: "var(--muted)" }}>Open problems</div>
      <div style={{ marginTop: 6, display: "flex", gap: 8, flexWrap: "wrap" }}>
        {loading ? <Skeleton width={90} height={24} /> : byPriority ? <>{badge("P1", p1, p1 > 0)}{badge("P2", p2, false)}</> : "No data"}
      </div>
    </div>
  );
}
