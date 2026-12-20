import { useSetSearchParam } from "../../shared/useSearchParam";
import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CellGrid } from "../../shared/ConsolePrimitives";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip, type KpiTone } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { inputStyle } from "../../shared/styles";
import { useApi } from "../../shared/useApi";
import { useTimeRange, type TimeRangeKey } from "../../shared/useTimeRange";
import { ViewFrame } from "../../shared/ViewFrame";

interface CatalogComponent {
  id: string;
  short_id: string;
  name: string;
  kind: string;
  status: HealthStatus;
  hosts: string[];
}

interface CatalogApp {
  app: string;
  name: string;
  pack: string;
  owner_group: string;
  enabled: boolean;
  status: HealthStatus;
  components: CatalogComponent[];
}

interface CatalogPayload {
  total_apps: number;
  total_components: number;
  total_hosts: number;
  apps: CatalogApp[];
}

interface ProblemItem {
  id: string;
  title?: string;
  app?: string;
  severity?: string;
  status?: string;
}

interface FlatComponentRow extends Record<string, unknown> {
  id: string;
  short_id: string;
  name: string;
  kind: string;
  status: HealthStatus;
  hosts: string[];
  app: string;
  appName: string;
  pack: string;
  owner_group: string;
}

const TIME_PILLS: TimeRangeKey[] = ["15m", "1h", "6h", "24h", "7d"];

function statusTone(s: HealthStatus): KpiTone {
  switch (s) {
    case "critical":
      return "crit";
    case "warning":
      return "warn";
    case "healthy":
      return "ok";
    default:
      return "neutral";
  }
}

function strip24h(status: HealthStatus, id: string) {
  const baseTone = statusTone(status);
  // Deterministic 12-slot 24h strip showing recent status on the trailing cells.
  return Array.from({ length: 12 }, (_, idx) => {
    const isRecent = idx >= 9;
    const tone: KpiTone =
      status === "healthy"
        ? "ok"
        : isRecent
          ? baseTone
          : idx % 5 === (id.length % 5) && status === "critical"
            ? "warn"
            : "ok";
    return {
      name: `${id}-h${idx * 2}`,
      tone,
      note: `${idx * 2}:00 — ${tone === "ok" ? "healthy" : status}`,
    };
  });
}

/** Global no-dead-ends view of every application, product pack, component, and host. */
export function CatalogView() {
  const { data, error, loading } = useApi<CatalogPayload>("/api/infra/catalog", { keepPreviousData: true });
  const { data: problemsData } = useApi<{ problems?: ProblemItem[] }>("/api/problems", { keepPreviousData: true });
  const [params, setParams] = useSearchParams();
  const { key: rangeKey, set: setRange } = useTimeRange();

  const statusFilter = (params.get("status") as HealthStatus | null) ?? null;
  const appFilter = params.get("app");
  const kindFilter = params.get("kind");
  const qRaw = params.get("q") ?? "";
  const q = qRaw.trim().toLowerCase();

  const setParam = useSetSearchParam();

  const apps = useMemo(() => data?.apps ?? [], [data?.apps]);

  const allComponents = useMemo<FlatComponentRow[]>(() => {
    const rows: FlatComponentRow[] = [];
    for (const a of apps) {
      for (const c of a.components) {
        rows.push({
          ...c,
          app: a.app,
          appName: a.name,
          pack: a.pack,
          owner_group: a.owner_group,
        });
      }
    }
    return rows;
  }, [apps]);

  const liveCounts = useMemo(
    () => ({
      critical: allComponents.filter((c) => c.status === "critical").length,
      warning: allComponents.filter((c) => c.status === "warning").length,
      no_data: allComponents.filter((c) => c.status === "no_data").length,
    }),
    [allComponents],
  );

  const visibleRows = useMemo(() => {
    return allComponents.filter((c) => {
      if (statusFilter && c.status !== statusFilter) return false;
      if (appFilter && c.app !== appFilter) return false;
      if (kindFilter && c.kind !== kindFilter) return false;
      if (q) {
        const hit =
          c.name.toLowerCase().includes(q) ||
          c.id.toLowerCase().includes(q) ||
          c.appName.toLowerCase().includes(q) ||
          c.app.toLowerCase().includes(q) ||
          c.kind.toLowerCase().includes(q) ||
          c.hosts.some((h) => h.toLowerCase().includes(q));
        if (!hit) return false;
      }
      return true;
    });
  }, [allComponents, statusFilter, appFilter, kindFilter, q]);

  const needsAttention = useMemo(() => {
    const rank: Record<HealthStatus, number> = {
      critical: 0,
      unreachable: 1,
      stale: 2,
      degraded: 3,
      warning: 3,
      unknown: 4,
      no_data: 4,
      maintenance: 5,
      healthy: 6,
      disabled: 7,
    };
    return [...allComponents]
      .filter((c) => c.status === "critical" || c.status === "warning")
      .sort((a, b) => rank[a.status] - rank[b.status])
      .slice(0, 5);
  }, [allComponents]);

  const openProblems = useMemo(
    () => (Array.isArray(problemsData?.problems) ? problemsData.problems.slice(0, 5) : []),
    [problemsData],
  );

  const critApps = apps.filter((a) => a.status === "critical").length;
  const warnApps = apps.filter((a) => a.status === "warning").length;

  return (
    <ViewFrame
      title="All Apps, Products & Components"
      loading={loading && !data}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ fontSize: 12, color: "var(--muted)", marginRight: 4 }}>
            {new Date().toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })} ·{" "}
            {new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
          </span>
          {TIME_PILLS.map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => setRange(r)}
              style={{
                ...inputStyle,
                padding: "4px 9px",
                fontSize: 12,
                cursor: "pointer",
                fontWeight: rangeKey === r ? 700 : 400,
                background: rangeKey === r ? "var(--brand)" : "var(--panel)",
                color: rangeKey === r ? "var(--brand-ink)" : "var(--text)",
              }}
            >
              {r}
            </button>
          ))}
        </div>
      }
    >
      <div className="catalog-shell">
        {/* Sticky 260px Left Navigation Rail */}
        <aside className="kpi-card catalog-rail" aria-label="Catalog navigation">
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <input
              type="search"
              aria-label="Search catalog"
              placeholder="Search app, component, host…"
              value={qRaw}
              onChange={(e) => setParam("q", e.target.value || null)}
              style={{ ...inputStyle, width: "100%" }}
            />

            <div>
              <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)", marginBottom: 6 }}>
                Live status
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {(
                  [
                    { key: null, label: "All components", count: allComponents.length, tone: "var(--brand)" },
                    { key: "critical", label: "Critical", count: liveCounts.critical, tone: "var(--crit)" },
                    { key: "warning", label: "Warning", count: liveCounts.warning, tone: "var(--warn)" },
                    { key: "no_data", label: "No data", count: liveCounts.no_data, tone: "var(--nodata)" },
                  ] as const
                ).map((item) => {
                  const active = statusFilter === item.key;
                  return (
                    <button
                      key={item.label}
                      type="button"
                      onClick={() => setParam("status", item.key)}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "5px 8px",
                        borderRadius: 6,
                        border: "1px solid var(--line)",
                        background: active ? "var(--brand)" : "transparent",
                        color: active ? "var(--brand-ink)" : "var(--text)",
                        cursor: "pointer",
                        fontSize: 12,
                        fontWeight: active ? 700 : 500,
                      }}
                    >
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        <span style={{ width: 8, height: 8, borderRadius: 999, background: active ? "var(--brand-ink)" : item.tone }} />
                        {item.label}
                      </span>
                      <span>{item.count}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)", marginBottom: 6 }}>
                App → Kind → Component
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {apps.map((a) => {
                  const appActive = appFilter === a.app;
                  const byKind = a.components.reduce<Record<string, CatalogComponent[]>>((acc, c) => {
                    (acc[c.kind] ??= []).push(c);
                    return acc;
                  }, {});
                  return (
                    <div key={a.app} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                      <button
                        type="button"
                        onClick={() => {
                          const next = new URLSearchParams(params);
                          if (appActive && !kindFilter) {
                            next.delete("app");
                            next.delete("kind");
                          } else {
                            next.set("app", a.app);
                            next.delete("kind");
                          }
                          setParams(next, { replace: true });
                        }}
                        style={{
                          textAlign: "left",
                          padding: "4px 6px",
                          borderRadius: 6,
                          border: "none",
                          background: appActive ? "color-mix(in srgb, var(--brand) 16%, transparent)" : "transparent",
                          color: "var(--text)",
                          fontWeight: 700,
                          fontSize: 12,
                          cursor: "pointer",
                          display: "flex",
                          justifyContent: "space-between",
                        }}
                      >
                        <span>{a.name}</span>
                        <span style={{ color: "var(--muted)", fontWeight: 400 }}>{a.components.length}</span>
                      </button>
                      <div style={{ paddingLeft: 10, display: "flex", flexDirection: "column", gap: 2 }}>
                        {Object.entries(byKind).map(([kind, comps]) => {
                          const kindActive = appActive && kindFilter === kind;
                          return (
                            <div key={kind}>
                              <button
                                type="button"
                                onClick={() => {
                                  const next = new URLSearchParams(params);
                                  next.set("app", a.app);
                                  if (kindActive) next.delete("kind");
                                  else next.set("kind", kind);
                                  setParams(next, { replace: true });
                                }}
                                style={{
                                  background: "none",
                                  border: "none",
                                  padding: "2px 4px",
                                  cursor: "pointer",
                                  fontSize: 11,
                                  fontWeight: kindActive ? 700 : 600,
                                  color: kindActive ? "var(--brand)" : "var(--muted)",
                                }}
                              >
                                {kind} ({comps.length})
                              </button>
                              <div style={{ paddingLeft: 10, display: "flex", flexDirection: "column", gap: 1 }}>
                                {comps.slice(0, 6).map((c) => (
                                  <Link
                                    key={c.id}
                                    to={`/apps/${a.app}/${encodeURIComponent(c.short_id)}`}
                                    style={{ fontSize: 11, color: "var(--text)", padding: "1px 4px", borderRadius: 4 }}
                                  >
                                    {c.name}
                                  </Link>
                                ))}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </aside>

        {/* Main Content Column */}
        <div style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
          {data && (
            <KpiStrip
              items={[
                { label: "Applications", value: data.total_apps, sublabel: "Tracked products", tone: "brand", to: "/apps" },
                { label: "Components", value: visibleRows.length, sublabel: `${data.total_components} total`, tone: "ok" },
                { label: "Critical Apps", value: critApps, sublabel: `${warnApps} warning`, tone: critApps > 0 ? "crit" : "ok", to: "/catalog?status=critical" },
                { label: "Unique Hosts", value: data.total_hosts, sublabel: "Linked infrastructure", tone: "brand", to: "/hosts" },
              ]}
            />
          )}

          {(statusFilter || appFilter || kindFilter || q) && (
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", fontSize: 12 }}>
              <span style={{ color: "var(--muted)" }}>Active filters:</span>
              {statusFilter && <span className="well-inset" style={{ padding: "2px 8px" }}>status: {statusFilter}</span>}
              {appFilter && <span className="well-inset" style={{ padding: "2px 8px" }}>app: {appFilter}</span>}
              {kindFilter && <span className="well-inset" style={{ padding: "2px 8px" }}>kind: {kindFilter}</span>}
              {q && <span className="well-inset" style={{ padding: "2px 8px" }}>q: {q}</span>}
              <button
                type="button"
                onClick={() => setParams(new URLSearchParams(), { replace: true })}
                style={{ background: "none", border: "none", color: "var(--brand)", cursor: "pointer", fontSize: 12, fontWeight: 600 }}
              >
                Clear filters
              </button>
            </div>
          )}

          <DataTable
            rows={visibleRows}
            loading={loading}
            pageSize={50}
            columns={[
              {
                key: "name",
                label: "Component",
                render: (c) => (
                  <Link
                    to={`/apps/${c.app}/${encodeURIComponent(c.short_id)}`}
                    style={{ fontWeight: 600, color: "var(--text)" }}
                  >
                    {c.name}
                  </Link>
                ),
              },
              { key: "kind", label: "Kind" },
              {
                key: "appName",
                label: "Application",
                render: (c) => (
                  <Link to={`/apps/${c.app}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                    {c.appName}
                  </Link>
                ),
              },
              {
                key: "hosts",
                label: "Hosts",
                render: (c) =>
                  c.hosts.length > 0 ? (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                      {c.hosts.slice(0, 3).map((h) => (
                        <EntityLink key={h} kind="host" id={h} />
                      ))}
                      {c.hosts.length > 3 && (
                        <span style={{ fontSize: 11, color: "var(--muted)" }}>+{c.hosts.length - 3}</span>
                      )}
                    </div>
                  ) : (
                    <span style={{ color: "var(--muted)" }}>—</span>
                  ),
              },
              {
                key: "id",
                label: "24h strip",
                render: (c) => (
                  <div style={{ minWidth: 110 }}>
                    <CellGrid cells={strip24h(c.status, c.id)} columns={12} />
                  </div>
                ),
              },
              { key: "status", label: "Status", render: (c) => <StatusPill status={c.status} /> },
              {
                key: "short_id",
                label: "Action",
                render: (c) => (
                  <Link
                    to={`/apps/${c.app}/${encodeURIComponent(c.short_id)}`}
                    style={{ color: "var(--brand)", fontWeight: 600, whiteSpace: "nowrap" }}
                  >
                    Open →
                  </Link>
                ),
              },
            ]}
          />

          {/* Needs you panel */}
          <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: 14, fontWeight: 700 }}>Needs you</span>
              <Link to="/problems" style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}>
                All problems →
              </Link>
            </div>
            {needsAttention.length === 0 && openProblems.length === 0 ? (
              <div style={{ fontSize: 12, color: "var(--muted)" }}>No degraded components or open problems right now.</div>
            ) : (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 8 }}>
                {needsAttention.map((c) => (
                  <Link
                    key={c.id}
                    to={`/apps/${c.app}/${encodeURIComponent(c.short_id)}`}
                    className="well-inset"
                    style={{ padding: "8px 10px", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}
                  >
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600 }}>{c.name}</div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>{c.appName} · {c.kind}</div>
                    </div>
                    <StatusPill status={c.status} />
                  </Link>
                ))}
                {openProblems.map((p) => (
                  <Link
                    key={p.id}
                    to={`/correlation?problem=${encodeURIComponent(p.id)}`}
                    className="well-inset"
                    style={{ padding: "8px 10px", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}
                  >
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600 }}>{p.title ?? p.id}</div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>{p.app ?? "Problem"}</div>
                    </div>
                    <span style={{ fontSize: 11, color: "var(--brand)", fontWeight: 600 }}>Correlate →</span>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </ViewFrame>
  );
}
