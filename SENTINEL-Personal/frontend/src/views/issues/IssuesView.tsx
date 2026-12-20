import { useState } from "react";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { StatTile } from "../../shared/StatTile";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { formatTime } from "../../shared/time";
import { Skeleton } from "../../shared/Skeleton";

export interface OpenIssue extends Record<string, unknown> {
  id: string;
  app: string;
  source: "jira" | "github";
  key: string;
  title: string;
  status: string;
  priority: string | null;
  priority_rank: number;
  kind: string | null;
  assignee: string | null;
  labels: string[];
  url: string;
  updated_at: string | null;
  stale: boolean;
}

interface AppCount extends Record<string, unknown> {
  app: string;
  jira: number;
  github: number;
  total: number;
  urgent: number;
  unassigned: number;
  stale: number;
}

interface SyncState extends Record<string, unknown> {
  app: string;
  source: string;
  at: string;
  ok: boolean;
  count: number;
  error: string | null;
}

export interface IssuesData {
  items: OpenIssue[];
  summary: { total: number; jira: number; github: number; urgent: number; unassigned: number; stale: number; by_app: AppCount[] };
  sources: Record<"jira" | "github", { configured: boolean; url: string | null }>;
  sync: SyncState[];
  stale_days: number;
}

const SOURCE_LABEL = { jira: "Jira", github: "GitHub" } as const;

function priorityPill(i: OpenIssue) {
  const status: HealthStatus = i.priority_rank <= 0 ? "critical" : i.priority_rank === 1 ? "warning" : i.priority_rank <= 4 ? "healthy" : "no_data";
  return <StatusPill status={status} label={i.priority ?? "None"} />;
}

function ago(iso: string | null): string {
  if (!iso) return "—";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

const selectStyle = {
  padding: "5px 8px",
  border: "1px solid var(--line)",
  borderRadius: 4,
  background: "var(--panel-solid)",
  color: "var(--text)",
  fontSize: 13,
} as const;

/** Open issues as a table with filters; used by the Open issues view and the app page. */
export function IssuesTable({ items, showApp = true }: { items: OpenIssue[]; showApp?: boolean }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <DataTable
        rows={items}
        pageSize={50}
        columns={[
          {
            key: "key",
            label: "Issue",
            render: (i) => (
              <a href={i.url} target="_blank" rel="noreferrer noopener" style={{ color: "var(--brand)", fontWeight: 500 }}>
                {i.key}
              </a>
            ),
          },
          { key: "title", label: "Title" },
          ...(showApp ? [{ key: "app", label: "App", render: (i: OpenIssue) => <EntityLink kind="app" id={i.app} /> }] : []),
          { key: "source", label: "Source", render: (i) => SOURCE_LABEL[i.source] },
          { key: "priority", label: "Priority", render: priorityPill, sort: (a, b) => a.priority_rank - b.priority_rank },
          { key: "status", label: "Status", render: (i) => [i.kind, i.status].filter(Boolean).join(" · ") },
          { key: "assignee", label: "Assignee", render: (i) => i.assignee ?? <span style={{ color: "var(--warn)" }}>Unassigned</span> },
          {
            key: "updated_at",
            label: "Updated",
            render: (i) => <span style={{ color: i.stale ? "var(--warn)" : undefined }}>{ago(i.updated_at)}</span>,
          },
        ]}
      />
    </div>
  );
}

/** Open Jira and GitHub issues of every app: counts, filters and the state of each read. */
export function IssuesView() {
  const { data, error, loading } = useApi<IssuesData>("/api/issues");
  const [app, setApp] = useState("");
  const [source, setSource] = useState("");
  const [text, setText] = useState("");
  const [urgentOnly, setUrgentOnly] = useState(false);

  const items = data?.items ?? [];
  const apps = [...new Set(items.map((i) => i.app))].sort();
  const needle = text.trim().toLowerCase();
  const shown = items.filter(
    (i) =>
      (!app || i.app === app) &&
      (!source || i.source === source) &&
      (!urgentOnly || i.priority_rank <= 1) &&
      (!needle || `${i.key} ${i.title} ${i.assignee ?? ""} ${i.labels.join(" ")}`.toLowerCase().includes(needle))
  );
  const failed = (data?.sync ?? []).filter((s) => !s.ok);
  const nothingConfigured = data && !data.sources.jira.configured && !data.sources.github.configured && items.length === 0;

  return (
    <ViewFrame title="Open issues" loading={loading && !data} error={error}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 12 }}>
        <StatTile label="Open issues" value={data?.summary.total} loading={loading && !data} />
        <StatTile label="Highest / high priority" value={data?.summary.urgent} loading={loading && !data} />
        <StatTile label="Unassigned" value={data?.summary.unassigned} loading={loading && !data} />
        <StatTile label={`Not updated in ${data?.stale_days ?? 30} days`} value={data?.summary.stale} loading={loading && !data} />
        <StatTile label="Jira" value={data?.summary.jira} loading={loading && !data} />
        <StatTile label="GitHub" value={data?.summary.github} loading={loading && !data} />
      </div>

      {failed.length > 0 && (
        <div role="alert" data-testid="issue-sync-errors" style={{ fontSize: 13, color: "var(--crit)" }}>
          {failed.map((f) => (
            <div key={`${f.app}:${f.source}`}>
              {f.app}: {SOURCE_LABEL[f.source as "jira" | "github"] ?? f.source} not read since {formatTime(f.at, "short")} ({f.error}).
              The list shows what the last good read found.
            </div>
          ))}
        </div>
      )}

      {nothingConfigured ? (
        <EmptyState message="Jira and GitHub are not set up. Set SENTINEL_JIRA_URL or SENTINEL_GITHUB_API_URL and add an issues: block to each app's YAML (see docs/guides/inventory.md)." />
      ) : (
        <>
          {(data?.summary.by_app.length ?? 0) > 0 && (
            <div style={{ overflowX: "auto" }}>
              <DataTable
                rows={data?.summary.by_app ?? []}
                onRowClick={(r) => setApp((cur) => (cur === r.app ? "" : r.app))}
                columns={[
                  { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
                  { key: "total", label: "Open" },
                  { key: "urgent", label: "High or above" },
                  { key: "unassigned", label: "Unassigned" },
                  { key: "stale", label: "Stale" },
                  { key: "jira", label: "Jira" },
                  { key: "github", label: "GitHub" },
                ]}
              />
            </div>
          )}

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <select aria-label="App" value={app} onChange={(e) => setApp(e.target.value)} style={selectStyle}>
              <option value="">All apps</option>
              {apps.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
            <select aria-label="Source" value={source} onChange={(e) => setSource(e.target.value)} style={selectStyle}>
              <option value="">Jira and GitHub</option>
              <option value="jira">Jira</option>
              <option value="github">GitHub</option>
            </select>
            <input
              aria-label="Search issues"
              placeholder="Search key, title, assignee, label"
              value={text}
              onChange={(e) => setText(e.target.value)}
              style={{ ...selectStyle, minWidth: 240 }}
            />
            <label style={{ fontSize: 13, display: "flex", gap: 4, alignItems: "center" }}>
              <input type="checkbox" checked={urgentOnly} onChange={(e) => setUrgentOnly(e.target.checked)} />
              High priority and above
            </label>
            <span style={{ fontSize: 12, color: "var(--muted)" }}>
              {shown.length} of {items.length}
            </span>
          </div>

          {shown.length === 0 && !loading ? <EmptyState message="No open issues match." /> : <IssuesTable items={shown} />}
        </>
      )}
    </ViewFrame>
  );
}

/** The app page's Issues tab: this app's open issues. */
export function AppIssues({ appId }: { appId: string }) {
  const { data, error, loading } = useApi<IssuesData>(`/api/issues?app=${encodeURIComponent(appId)}`);
  if (error) return <EmptyState message={error} />;
  if (loading && !data) return <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={60} radius={8} /></div>;
  const items = data?.items ?? [];
  if (items.length === 0) {
    return <EmptyState message="No open issues. Add an issues: block (Jira project or GitHub repos) to this app's YAML to list them here." />;
  }
  return <IssuesTable items={items} showApp={false} />;
}
