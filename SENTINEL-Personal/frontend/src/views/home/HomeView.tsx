import { useState } from "react";
import { Link } from "react-router-dom";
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
  const estateApi = useApi<EstateData>("/api/estate");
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

      <RisksTile />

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
