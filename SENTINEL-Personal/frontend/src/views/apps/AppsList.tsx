import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { inputStyle } from "../../shared/styles";
import { countsText, type AppCount } from "../../shared/appCounts";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface AppRow extends Record<string, unknown> {
  app: string;
  name: string;
  owner_group: string;
  status: HealthStatus;
  components: number;
  counts?: AppCount[];
}

export function AppsList() {
  const { data, error, loading } = useApi<{ apps?: AppRow[] }>("/api/apps");
  const [filter, setFilter] = useState("");
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const status = params.get("status");
  const rows = data?.apps ?? [];
  const count = (s: HealthStatus) => rows.filter((r) => r.status === s).length;
  const healthy = count("healthy");
  const crit = count("critical");
  const warn = count("warning");
  const silent = count("no_data");
  const healthyPct = rows.length ? `${Math.round((healthy / rows.length) * 100)}%` : undefined;

  const filtered = rows
    .filter((r) => !status || r.status === status)
    .filter(
      (r) =>
        r.app.toLowerCase().includes(filter.toLowerCase()) ||
        r.name.toLowerCase().includes(filter.toLowerCase())
    );

  return (
    <ViewFrame
      title="Applications"
      loading={loading && !data}
      error={error}
      actions={
        <input
          type="search"
          placeholder="Filter apps…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={inputStyle}
        />
      }
    >
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "Applications", value: rows.length, sublabel: status ? "Click to show all" : "In this environment", tone: "brand", delta: healthyPct ? `${healthyPct} healthy` : undefined, deltaGood: healthy === rows.length, to: "/apps" },
            { label: "Healthy", value: healthy, sublabel: "All components OK", tone: "ok", to: "/apps?status=healthy" },
            { label: "Warning", value: warn, sublabel: "At least one component degraded", tone: warn ? "warn" : "ok", to: "/apps?status=warning" },
            { label: "Critical", value: crit, sublabel: "A component is down", tone: crit ? "crit" : "ok", to: "/apps?status=critical" },
            { label: "No data", value: silent, sublabel: "No metrics received", tone: silent ? "warn" : "ok", to: "/apps?status=no_data" },
          ]}
        />
      )}

      {rows.length > 0 && (
        <div className="kpi-card">
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Application health breakdown</div>
          <Donut
            slices={[
              { label: "Healthy", value: healthy, color: "var(--ok)" },
              { label: "Warning", value: warn, color: "var(--warn)" },
              { label: "Critical", value: crit, color: "var(--crit)" },
              { label: "No data", value: silent, color: "var(--nodata)" },
            ]}
            onSelect={(label) => {
              const map: Record<string, string> = {
                Healthy: "/apps?status=healthy",
                Warning: "/apps?status=warning",
                Critical: "/apps?status=critical",
                "No data": "/apps?status=no_data",
              };
              if (map[label]) navigate(map[label]);
            }}
          />
        </div>
      )}

      {filtered.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 10 }}>
          {filtered.slice(0, 8).map((r) => (
            <Link
              key={r.app}
              to={`/apps/${r.app}`}
              className="kpi-card"
              style={{
                textDecoration: "none",
                color: "var(--text)",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ fontWeight: 600, fontSize: 14 }}>{r.name}</span>
                <StatusPill status={r.status} />
              </div>
              <div style={{ fontSize: 12, color: "var(--muted)" }}>
                {r.owner_group} · {r.components} components
              </div>
              <div style={{ fontSize: 11, color: "var(--brand)" }}>Open deep analysis →</div>
            </Link>
          ))}
        </div>
      )}

      <DataTable
        rows={filtered}
        loading={loading}
        columns={[
          { key: "name", label: "App", render: (r) => <EntityLink kind="app" id={r.app} label={r.name} /> },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
          { key: "owner_group", label: "Owner" },
          { key: "components", label: "Components" },
          { key: "counts", label: "Size", render: (r) => countsText(r.counts) || "—" },
        ]}
      />
    </ViewFrame>
  );
}
