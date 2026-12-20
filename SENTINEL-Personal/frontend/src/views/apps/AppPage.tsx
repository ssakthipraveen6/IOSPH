import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { apiKey, queryClient } from "../../api/queryClient";
import { AppMapTab } from "./AppMapTab";
import { NetworkPathsTab } from "./NetworkPathsTab";
import { ScopedChanges } from "../../shared/ScopedChanges";
import { ScopedLogs } from "../../shared/ScopedLogs";
import { DataTable } from "../../shared/DataTable";
import { Meter } from "../../shared/ConsolePrimitives";
import { AppIssues } from "../issues/IssuesView";
import { AppTransactions } from "../traces/AppTransactions";
import { EntityLink } from "../../shared/EntityLink";
import { FixRequestButton } from "../../shared/FixRequestButton";
import { FollowButton } from "../../shared/FollowButton";
import { KpiStrip } from "../../shared/KpiStrip";
import { Skeleton } from "../../shared/Skeleton";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { Tile } from "../../shared/Tile";
import { TimeSeries } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { useEnv } from "../../shell/EnvContext";
import { JenkinsOps } from "./JenkinsOps";
import type { AppCount } from "../../shared/appCounts";
import { formatTime } from "../../shared/time";

interface KeySignalItem {
  id: string;
  title: string;
  unit: string;
  pinned: boolean;
  value: number | null;
  state: HealthStatus;
  sparkline: [number, number][];
}

interface LogPatternItem {
  id: string;
  title: string;
  match: string;
  severity: string;
  hint: string;
  count_15m: number;
  count_24h: number;
  last_seen: string | null;
}

interface NodeGroupItem {
  id: string;
  name: string;
  expected: number;
  online: number | null;
  status: HealthStatus;
  note?: string | null;
}

interface AppKeyData {
  signals: KeySignalItem[];
  log_patterns: LogPatternItem[];
  node_groups: NodeGroupItem[];
}

interface AppDetail {
  app: string;
  name: string;
  pack?: string;
  profile?: string | null;
  status: HealthStatus;
  counts?: AppCount[];
  golden_signals: Record<string, [number, number][]>;
  components: Array<Record<string, unknown> & { id: string; name: string; kind: string; status: HealthStatus; owner_group: string; down_kind?: string | null }>;
  recent_logs: Array<{ at: string; level: string; message: string }>;
  open_alerts: Array<{ id: string; severity: string; message: string }>;
}

interface ComponentDetailPayload {
  component: { id: string; short_id: string; name: string; kind: string; status: HealthStatus; hosts: string[] };
  cards: Array<{ label: string; value: string }>;
  unit: string;
  chart_title: string;
  timeseries: Array<{ label: string; points: [number, number | null][] }>;
}

export function AppPage() {
  const { app, comp } = useParams<{ app: string; comp?: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const env = useEnv();
  const [selectedGroup, setSelectedGroup] = useState<string | null>(null);
  const urlTab = searchParams.get("tab");
  const [tab, setTab] = useState<"overview" | "map" | "paths" | "components" | "logs" | "changes" | "transactions" | "issues" | "ops" | "geo">(
    urlTab === "map" ? "map" : urlTab === "paths" ? "paths" : "overview"
  );
  useEffect(() => {
    setSelectedGroup(null);
  }, [app, env]);

  const appApi = useApi<AppDetail>(app ? `/api/apps/${app}` : null);
  // Tabs follow the app's pack (set in its YAML), so prod apps need not use fixed ids.
  const pack = appApi.data?.pack;
  const isJenkins = pack === "jenkins";
  const isGeo = pack === "artifactory" || pack === "bitbucket";
  const keyApi = useApi<AppKeyData>(app ? `/api/apps/${app}/key` : null);
  const compApi = useApi<ComponentDetailPayload>(
    app && comp ? `/api/apps/${app}/components/${encodeURIComponent(comp)}` : null
  );
  const geoApi = useApi<{
    regions?: Array<{ region: string; role: string; components: number; storage_pct: number | null }>;
    lag_series?: Array<{ label: string; points: [number, number | null][] }>;
  }>(app && isGeo && tab === "geo" ? `/api/infra/geo/${encodeURIComponent(app)}` : null);
  const excelApi = useApi<{ apps?: Array<{ app: string }> }>("/api/excel-dashboards");
  const catalogueApi = useApi<{ actions?: Array<{ component_id: string; action_id: string; title: string }> }>(
    comp ? "/api/actions/catalogue" : null
  );
  const groupApi = useApi<{ members?: Array<{ name: string; state: string; last_seen?: string }> }>(
    app && selectedGroup ? `/api/apps/${app}/groups/${selectedGroup}` : null
  );

  const data = appApi.data;
  const keyData = keyApi.data;
  const cachedApps = queryClient.getQueryData<{ apps?: Array<{ app: string; name?: string }> }>(
    apiKey("/api/apps", env)
  );
  const cachedName = cachedApps?.apps?.find((a) => a.app === app)?.name;
  const displayName = data?.name ?? cachedName ?? app ?? "";
  const hasExcelDash = Boolean(app && excelApi.data?.apps?.some((a) => a.app === app));
  const compActions = comp
    ? (catalogueApi.data?.actions ?? []).filter((a) => a.component_id === `${app}/${comp}`)
    : [];
  const groupMembers = groupApi.data?.members ?? [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 20 }}>{displayName}</h2>
        {appApi.loading && !data ? (
          <Skeleton width={70} height={22} radius={12} />
        ) : data ? (
          <StatusPill status={data.status} />
        ) : null}
        {(data?.counts ?? []).map((c) => (
          <span
            key={c.key}
            title={c.updated_at ? `From the ${displayName} API, ${formatTime(c.updated_at, "full")}` : undefined}
            style={{ fontSize: 13, padding: "2px 10px", borderRadius: 12, border: "1px solid var(--line)", background: "var(--panel)" }}
          >
            <strong>{c.value.toLocaleString()}</strong> {c.label.toLowerCase()}
          </span>
        ))}
        {comp && <span style={{ color: "var(--muted)", fontSize: 13 }}>Component: {app}/{comp}</span>}
        {hasExcelDash && (
          <Link to={`/excel-dashboards?app=${encodeURIComponent(app ?? "")}`} style={{ fontSize: 13, color: "var(--brand)" }}>
            Dashboard
          </Link>
        )}
        {app && (
          <button
            type="button"
            onClick={async () => {
              await apiFetch(`/api/switches/app/${encodeURIComponent(app)}`, {
                method: "PUT",
                body: JSON.stringify({
                  on: false,
                  reason: `Paused from ${app} detail header`,
                  until: new Date(Date.now() + 3600 * 1000).toISOString(),
                }),
              });
              window.dispatchEvent(new CustomEvent("sentinel:switches-updated"));
            }}
            style={{
              marginLeft: "auto",
              padding: "4px 10px",
              fontSize: 12,
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: "var(--panel)",
              color: "var(--text)",
              cursor: "pointer",
            }}
          >
            Pause alerts (1h)
          </button>
        )}
        <Link to="/features" style={{ fontSize: 12, color: "var(--muted)" }}>
          Switches
        </Link>
        {app && <FollowButton app={app} />}
      </div>

      {appApi.error && !data && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>
          {appApi.error}
        </div>
      )}

      {comp && compApi.data && (
        <div className="kpi-card" style={{ borderTop: "3px solid var(--brand)", display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <strong style={{ fontSize: 15 }}>Component deep analysis: {compApi.data.component.name}</strong>
            <StatusPill status={compApi.data.component.status} />
            <span style={{ fontSize: 12, color: "var(--muted)" }}>kind: {compApi.data.component.kind}</span>
            <Link to={`/apps/${app}`} style={{ marginLeft: "auto", fontSize: 12, color: "var(--brand)" }}>
              Clear component focus
            </Link>
          </div>
          {compApi.data.cards.length > 0 && (
            <KpiStrip
              items={compApi.data.cards.map((c) => ({
                label: c.label,
                value: c.value,
                tone: compApi.data?.component.status === "critical" ? "crit" : compApi.data?.component.status === "warning" ? "warn" : "ok",
              }))}
            />
          )}
          <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 10 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>{compApi.data.chart_title}</div>
            <TimeSeries series={compApi.data.timeseries} unit={compApi.data.unit} height={150} />
          </div>
          {compApi.data.component.hosts.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", fontSize: 12 }}>
              <span style={{ color: "var(--muted)" }}>Hosts:</span>
              {compApi.data.component.hosts.map((h) => (
                <EntityLink key={h} kind="host" id={h} />
              ))}
            </div>
          )}
        </div>
      )}

      {comp && compActions.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <span style={{ fontSize: 13, fontWeight: 600 }}>Fix actions:</span>
          {compActions.map((a) => (
            <FixRequestButton
              key={a.action_id}
              componentId={`${app}/${comp}`}
              actionId={a.action_id}
              label={`Request ${a.title}`}
            />
          ))}
        </div>
      )}

      <div style={{ display: "flex", gap: 8, borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
        {(["overview", "map", "paths", "components", "logs", "changes", "transactions", "issues", ...(isJenkins ? ["ops" as const] : []), ...(isGeo ? ["geo" as const] : [])] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => {
              setTab(t);
              const next = new URLSearchParams(searchParams);
              if (t === "overview") next.delete("tab");
              else next.set("tab", t);
              setSearchParams(next, { replace: true });
            }}
            style={{
              padding: "6px 12px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: tab === t ? "var(--brand)" : "var(--panel)",
              color: tab === t ? "#ffffff" : "var(--text)",
              cursor: "pointer",
              textTransform: "capitalize",
            }}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "map" && app && <AppMapTab appId={app} />}
      {tab === "paths" && app && <NetworkPathsTab appId={app} />}

      {tab === "overview" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {keyData && (keyData.signals.length > 0 || keyData.node_groups.length > 0) && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {keyData.node_groups.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {keyData.node_groups.map((g) => (
                    <button
                      key={g.id}
                      type="button"
                      onClick={() => setSelectedGroup(g.id)}
                      style={{
                        background: "var(--panel)",
                        border: "1px solid var(--line)",
                        borderRadius: 6,
                        padding: "8px 12px",
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        fontSize: 13,
                        cursor: "pointer",
                        color: "var(--text)",
                      }}
                    >
                      <span style={{ fontWeight: 600 }}>{g.name}</span>
                      <span>
                        {g.online !== null ? g.online : "?"} / {g.expected} online
                      </span>
                      <StatusPill status={g.status} />
                    </button>
                  ))}
                </div>
              )}
              {selectedGroup && (
                <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
                  <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 8 }}>Group members: {selectedGroup}</div>
                  <DataTable
                    rows={groupMembers}
                    loading={groupApi.loading}
                    columns={[
                      { key: "name", label: "Host", render: (m) => <EntityLink kind="host" id={m.name} /> },
                      { key: "state", label: "State" },
                      { key: "last_seen", label: "Last seen", render: (m) => m.last_seen ?? "—" },
                    ]}
                  />
                </div>
              )}
              {keyData.signals.filter((s) => s.pinned).length > 0 && (
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
                  {keyData.signals
                    .filter((s) => s.pinned)
                    .map((sig) => (
                      <div
                        key={sig.id}
                        data-testid={`pinned-signal-${sig.id}`}
                        style={{
                          background: "var(--panel)",
                          border: "1px solid var(--line)",
                          borderRadius: 8,
                          padding: 12,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span style={{ fontSize: 12, fontWeight: 600 }}>{sig.title}</span>
                          <StatusPill status={sig.state} />
                        </div>
                        <div style={{ fontSize: 20, fontWeight: 700, marginTop: 6 }}>
                          {sig.value !== null ? `${sig.value}${sig.unit ? ` ${sig.unit}` : ""}` : "No data"}
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>
          )}

          {keyData && keyData.log_patterns.length > 0 && (
            <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 8 }}>Crucial logs</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {keyData.log_patterns.map((p) => (
                  <div
                    key={p.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      fontSize: 13,
                      borderBottom: "1px solid var(--line)",
                      paddingBottom: 6,
                    }}
                  >
                    <div>
                      <Link to={`/logs?app=${app}&q=${encodeURIComponent(p.match)}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                        {p.title}
                      </Link>
                      {p.hint && <span style={{ color: "var(--muted)", marginLeft: 8, fontSize: 12 }}>{p.hint}</span>}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--muted)" }}>
                      15m: <strong>{p.count_15m}</strong> · 24h: <strong>{p.count_24h}</strong>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <Tile title="Golden signals" state={appApi} minHeight={180} isEmpty={(d) => Object.keys(d.golden_signals).length === 0}>
            {(d) => (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
                {Object.entries(d.golden_signals).map(([sig, pts]) => (
                  <div key={sig} style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
                    <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>{sig}</div>
                    <TimeSeries series={[{ label: sig, points: pts }]} />
                  </div>
                ))}
              </div>
            )}
          </Tile>
        </div>
      )}

      {tab === "components" && (
        <DataTable
          rows={data?.components ?? []}
          loading={appApi.loading}
          columns={[
            { key: "id", label: "Component", render: (r) => <EntityLink kind="component" id={r.id} /> },
            { key: "kind", label: "Kind" },
            { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} downKind={r.down_kind} /> },
            { key: "owner_group", label: "Owner" },
          ]}
        />
      )}

      {tab === "logs" && <ScopedLogs app={app} />}

      {tab === "changes" && <ScopedChanges app={app} />}

      {tab === "transactions" && app && <AppTransactions app={app} />}
      {tab === "issues" && app && <AppIssues appId={app} />}

      {tab === "ops" && isJenkins && <JenkinsOps />}

      {tab === "geo" && isGeo && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10 }}>
            {(geoApi.data?.regions ?? []).map((r) => (
              <div key={r.region} className="kpi-card" style={{ borderTop: `3px solid ${r.role === "Primary" ? "var(--brand)" : "var(--ok)"}` }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700, fontSize: 14 }}>
                  <span>{r.region}</span>
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>{r.role}</span>
                </div>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 4 }}>
                  {r.components} components
                </div>
                {r.storage_pct !== null && (
                  <div style={{ marginTop: 8 }}>
                    <Meter pct={r.storage_pct} tone={r.storage_pct >= 85 ? "warn" : "ok"} />
                  </div>
                )}
              </div>
            ))}
          </div>
          <div className="kpi-card">
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>Replication lag (1h)</div>
            <TimeSeries series={geoApi.data?.lag_series ?? []} unit="s" height={160} />
          </div>
        </div>
      )}
    </div>
  );
}
