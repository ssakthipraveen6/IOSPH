import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiKey, queryClient } from "../../api/queryClient";
import { ScopedChanges } from "../../shared/ScopedChanges";
import { ScopedLogs } from "../../shared/ScopedLogs";
import { DataTable } from "../../shared/DataTable";
import { AppIssues } from "../issues/IssuesView";
import { AppTransactions } from "../traces/AppTransactions";
import { EntityLink } from "../../shared/EntityLink";
import { FixRequestButton } from "../../shared/FixRequestButton";
import { Skeleton } from "../../shared/Skeleton";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { Tile } from "../../shared/Tile";
import { TimeSeries } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { useEnv } from "../../shell/EnvContext";
import { JenkinsOps } from "./JenkinsOps";
import type { AppCount } from "../../shared/appCounts";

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
  status: HealthStatus;
  counts?: AppCount[];
  golden_signals: Record<string, [number, number][]>;
  components: Array<Record<string, unknown> & { id: string; name: string; kind: string; status: HealthStatus; owner_group: string }>;
  recent_logs: Array<{ at: string; level: string; message: string }>;
  open_alerts: Array<{ id: string; severity: string; message: string }>;
}

export function AppPage() {
  const { app, comp } = useParams<{ app: string; comp?: string }>();
  const env = useEnv();
  const [selectedGroup, setSelectedGroup] = useState<string | null>(null);
  const [tab, setTab] = useState<"overview" | "components" | "logs" | "changes" | "transactions" | "issues" | "ops">("overview");

  useEffect(() => {
    setSelectedGroup(null);
  }, [app, env]);

  const appApi = useApi<AppDetail>(app ? `/api/apps/${app}` : null);
  const keyApi = useApi<AppKeyData>(app ? `/api/apps/${app}/key` : null);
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
            title={c.updated_at ? `From the ${displayName} API, ${new Date(c.updated_at).toLocaleString()}` : undefined}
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
      </div>

      {appApi.error && !data && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>
          {appApi.error}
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
        {(["overview", "components", "logs", "changes", "transactions", "issues", ...(app === "jenkins" ? ["ops" as const] : [])] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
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
            { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
            { key: "owner_group", label: "Owner" },
          ]}
        />
      )}

      {tab === "logs" && <ScopedLogs app={app} />}

      {tab === "changes" && <ScopedChanges app={app} />}

      {tab === "transactions" && app && <AppTransactions app={app} />}
      {tab === "issues" && app && <AppIssues appId={app} />}

      {tab === "ops" && app === "jenkins" && <JenkinsOps />}
    </div>
  );
}
