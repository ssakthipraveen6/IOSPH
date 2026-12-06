import { useSetSearchParam } from "../../shared/useSearchParam";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CapacityBar } from "../../shared/CapacityBar";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EntityLink } from "../../shared/EntityLink";
import { DistributionBar } from "../../shared/MiniSparkline";
import { StatTile } from "../../shared/StatTile";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { inputStyle } from "../../shared/styles";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

const HOSTS_DEFAULTS = ["all", "flat"] as const;

interface HostRow extends Record<string, unknown> {
  host: string;
  app: string | null;
  component?: string | null;
  pool?: string | null;
  os: string | null;
  site: string;
  status: HealthStatus;
  cpu_pct: number | null;
  mem_pct: number | null;
  worst_disk_pct: number | null;
  agent_version: string | null;
  not_in_inventory: boolean;
}

const HOT_PCT = 85;

function isHot(r: HostRow): boolean {
  return [r.cpu_pct, r.mem_pct, r.worst_disk_pct].some((v) => v !== null && v >= HOT_PCT);
}

function avg(values: (number | null)[]): number | null {
  const nums = values.filter((v): v is number => v !== null);
  return nums.length ? Math.round(nums.reduce((a, b) => a + b, 0) / nums.length) : null;
}

function bar(v: number | null) {
  return v === null ? <span style={{ color: "var(--muted)" }}>No data</span> : <CapacityBar pct={v} />;
}

const chip = (active: boolean) =>
  ({
    ...inputStyle,
    cursor: "pointer",
    fontWeight: active ? 600 : 400,
    background: active ? "var(--brand)" : "var(--panel)",
    color: active ? "#fff" : "var(--text)",
  }) as const;

export function HostsList() {
  const { data, error, loading } = useApi<{ hosts?: HostRow[] }>("/api/hosts", { keepPreviousData: true });
  const [params] = useSearchParams();
  const [filter, setFilter] = useState("");
  const os = params.get("os") ?? "all";
  const show = params.get("show") ?? "all";
  const appFilter = params.get("app") ?? "all";
  const groupBy = (params.get("group") as "flat" | "app" | "pool" | null) ?? "flat";
  const rows = data?.hosts ?? [];
  const first = loading && !data;

  const setParam = useSetSearchParam(HOSTS_DEFAULTS);
  const showLink = (s: string) => `/hosts?${new URLSearchParams({ ...(os !== "all" && { os }), ...(appFilter !== "all" && { app: appFilter }), show: s })}`;

  const appOptions = Array.from(new Set(rows.map((r) => r.app).filter((a): a is string => Boolean(a)))).sort();
  const hasUnassigned = rows.some((r) => !r.app);

  const inApp = rows.filter((r) => {
    if (appFilter === "all") return true;
    if (appFilter === "__unassigned__") return !r.app;
    return r.app === appFilter;
  });
  const inOs = inApp.filter((r) => os === "all" || r.os === os);
  const down = inOs.filter((r) => r.status === "critical");
  const silent = inOs.filter((r) => r.status === "no_data");
  const hot = inOs.filter(isHot);

  const q = filter.trim().toLowerCase();
  const filtered = inOs
    .filter(
      (r) =>
        show === "all" ||
        (show === "down" ? r.status === "critical" : show === "silent" ? r.status === "no_data" : isHot(r)),
    )
    .filter(
      (r) =>
        !q ||
        r.host.toLowerCase().includes(q) ||
        (r.app ?? "").toLowerCase().includes(q) ||
        (r.pool ?? "").toLowerCase().includes(q),
    );

  return (
    <ViewFrame
      title="Hosts"
      loading={first}
      error={error}
      actions={
        <input
          type="search"
          placeholder="Filter hosts…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={inputStyle}
        />
      }
    >
      <div
        style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12, marginBottom: 12 }}
      >
        <StatTile
          label="Hosts"
          value={inOs.length}
          hint={`${inOs.length - silent.length} reporting, ${silent.length} silent`}
          loading={first}
        />
        <StatTile
          label="Down"
          value={down.length}
          hint="Agent reports the host down"
          tone={down.length ? "crit" : "ok"}
          to={showLink("down")}
          loading={first}
        />
        <StatTile
          label="Silent"
          value={silent.length}
          hint="No metrics received"
          tone={silent.length ? "warn" : "ok"}
          to={showLink("silent")}
          loading={first}
        />
        <StatTile
          label={`Running hot (≥${HOT_PCT}%)`}
          value={hot.length}
          hint="CPU, memory or a disk"
          tone={hot.length ? "warn" : "ok"}
          to={showLink("hot")}
          loading={first}
        />
        <StatTile label="Average CPU" value={avg(inOs.map((r) => r.cpu_pct))} unit="%" hint="Reporting hosts" loading={first} />
        <StatTile label="Average memory" value={avg(inOs.map((r) => r.mem_pct))} unit="%" hint="Reporting hosts" loading={first} />
      </div>

      {inOs.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 12, marginBottom: 12 }}>
          <div className="kpi-card">
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Agent version distribution</div>
            <DistributionBar
              segments={Object.entries(
                inOs.reduce<Record<string, number>>((acc, r) => {
                  const ver = r.agent_version || "unreported";
                  acc[ver] = (acc[ver] ?? 0) + 1;
                  return acc;
                }, {})
              ).map(([label, count]) => ({ label, count }))}
            />
          </div>
          <div className="kpi-card">
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Fleet status breakdown</div>
            <Donut
              slices={[
                { label: "Healthy", value: inOs.filter((r) => r.status === "healthy").length, color: "var(--ok)" },
                { label: "Hot / warn", value: hot.length, color: "var(--warn)" },
                { label: "Down", value: down.length, color: "var(--crit)" },
                { label: "Silent", value: silent.length, color: "var(--nodata)" },
              ]}
              onSelect={(label) => {
                if (label === "Down") setParam("show", "down");
                else if (label === "Silent") setParam("show", "silent");
                else if (label === "Hot / warn") setParam("show", "hot");
                else setParam("show", "all");
              }}
            />
          </div>
        </div>
      )}

      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12, alignItems: "center" }}>
        <select
          aria-label="Filter by app"
          value={appFilter}
          onChange={(e) => setParam("app", e.target.value)}
          style={inputStyle}
        >
          <option value="all">All apps</option>
          {appOptions.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
          {hasUnassigned && <option value="__unassigned__">Not in inventory</option>}
        </select>
        <span style={{ width: 6 }} />
        {(["all", "linux", "windows"] as const).map((o) => (
          <button key={o} type="button" style={chip(os === o)} onClick={() => setParam("os", o)}>
            {o === "all" ? "All OS" : o === "linux" ? "Linux" : "Windows"}
          </button>
        ))}
        <span style={{ width: 6 }} />
        {(["all", "down", "silent", "hot"] as const).map((s) => (
          <button key={s} type="button" style={chip(show === s)} onClick={() => setParam("show", s)}>
            {s === "all" ? "All hosts" : s === "down" ? "Down" : s === "silent" ? "Silent" : "Running hot"}
          </button>
        ))}
        <span style={{ width: 6 }} />
        {(
          [
            { key: "flat", label: "Flat" },
            { key: "app", label: "Group by App" },
            { key: "pool", label: "Group by Pool" },
          ] as const
        ).map((g) => (
          <button key={g.key} type="button" style={chip(groupBy === g.key)} onClick={() => setParam("group", g.key)}>
            {g.label}
          </button>
        ))}
      </div>

      {groupBy === "flat" ? (
        <DataTable
          rows={filtered}
          loading={loading}
          pageSize={50}
          columns={[
            { key: "host", label: "Host", render: (r) => <EntityLink kind="host" id={r.host} /> },
            {
              key: "app",
              label: "App",
              render: (r) => (r.app ? <EntityLink kind="app" id={r.app} /> : "Not in inventory"),
            },
            {
              key: "pool",
              label: "Pool",
              render: (r) => (r.pool ? String(r.pool) : "—"),
            },
            {
              key: "os",
              label: "OS",
              render: (r) => (r.os === "windows" ? "Windows" : r.os === "linux" ? "Linux" : (r.os ?? "—")),
            },
            { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
            { key: "cpu_pct", label: "CPU", render: (r) => bar(r.cpu_pct) },
            { key: "mem_pct", label: "Memory", render: (r) => bar(r.mem_pct) },
            { key: "worst_disk_pct", label: "Fullest disk", render: (r) => bar(r.worst_disk_pct) },
            { key: "site", label: "Site" },
          ]}
        />
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {Object.entries(
            filtered.reduce<Record<string, { app: string | null; pool: string | null; rows: HostRow[] }>>((acc, r) => {
              const key =
                groupBy === "app"
                  ? r.app ?? "__unassigned__"
                  : r.app
                    ? `${r.app}::${r.pool ?? "default"}`
                    : "__unassigned__";
              if (!acc[key]) {
                acc[key] = { app: r.app, pool: r.pool ?? null, rows: [] };
              }
              acc[key].rows.push(r);
              return acc;
            }, {}),
          )
            .sort(([a], [b]) => a.localeCompare(b))
            .map(([key, grp]) => {
              const upCount = grp.rows.filter((r) => r.status === "healthy").length;
              const critCount = grp.rows.filter((r) => r.status === "critical").length;
              const warnCount = grp.rows.filter((r) => r.status === "warning").length;
              return (
                <div key={key} className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      {grp.app ? (
                        <Link to={`/apps/${encodeURIComponent(grp.app)}`} style={{ fontWeight: 700, fontSize: 14, color: "var(--brand)" }}>
                          {grp.app}
                        </Link>
                      ) : (
                        <span style={{ fontWeight: 700, fontSize: 14 }}>Not in inventory</span>
                      )}
                      {groupBy === "pool" && grp.pool && (
                        <span className="well-inset" style={{ fontSize: 11, padding: "2px 8px", color: "var(--muted)" }}>
                          pool: {grp.pool}
                        </span>
                      )}
                    </div>
                    <div style={{ display: "flex", gap: 10, fontSize: 12, color: "var(--muted)" }}>
                      <span>{grp.rows.length} hosts</span>
                      <span style={{ color: "var(--ok)", fontWeight: 600 }}>{upCount} healthy</span>
                      {warnCount > 0 && <span style={{ color: "var(--warn)", fontWeight: 600 }}>{warnCount} warn</span>}
                      {critCount > 0 && <span style={{ color: "var(--crit)", fontWeight: 600 }}>{critCount} down</span>}
                    </div>
                  </div>
                  <DataTable
                    rows={grp.rows}
                    loading={loading}
                    pageSize={50}
                    columns={[
                      { key: "host", label: "Host", render: (r) => <EntityLink kind="host" id={r.host} /> },
                      { key: "pool", label: "Pool", render: (r) => (r.pool ? String(r.pool) : "—") },
                      { key: "os", label: "OS", render: (r) => (r.os === "windows" ? "Windows" : r.os === "linux" ? "Linux" : (r.os ?? "—")) },
                      { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
                      { key: "cpu_pct", label: "CPU", render: (r) => bar(r.cpu_pct) },
                      { key: "mem_pct", label: "Memory", render: (r) => bar(r.mem_pct) },
                      { key: "worst_disk_pct", label: "Fullest disk", render: (r) => bar(r.worst_disk_pct) },
                    ]}
                  />
                </div>
              );
            })}
        </div>
      )}
    </ViewFrame>
  );
}
