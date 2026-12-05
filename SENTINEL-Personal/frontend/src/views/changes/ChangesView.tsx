import { useState } from "react";
import { Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface TimelineItem extends Record<string, unknown> {
  source: string;
  at: string;
  app: string | null;
  component: string | null;
  host: string | null;
  summary: string;
}

export function ChangesView() {
  const [appFilter, setAppFilter] = useState("");
  const [hostFilter, setHostFilter] = useState("");

  const params = new URLSearchParams();
  if (appFilter) params.set("app", appFilter);
  if (hostFilter) params.set("host", hostFilter);
  const { data, error, loading } = useApi<{ timeline?: TimelineItem[]; changes?: Array<Record<string, unknown>> }>(
    `/api/changes?${params.toString()}`,
    { keepPreviousData: true }
  );

  const timeline: TimelineItem[] = data
    ? Array.isArray(data.timeline)
      ? data.timeline
      : (data.changes ?? []).map((c) => ({
          source: "servicenow",
          at: String(c.closed_at ?? c.planned_start ?? ""),
          app: null,
          component: String(c.ci ?? ""),
          host: null,
          summary: `${c.number}: ${c.short_description} (${c.state})`,
        }))
    : [];

  return (
    <ViewFrame
      title="Changes & maintenance"
      loading={loading && !data}
      error={error}
      actions={
        <Link to="/maintenance" style={{ fontSize: 13, color: "var(--brand)" }}>
          Maintenance windows
        </Link>
      }
    >
      <div style={{ display: "flex", gap: 8 }}>
          <input
            type="text"
            placeholder="Filter by app..."
            value={appFilter}
            onChange={(e) => setAppFilter(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          />
          <input
            type="text"
            placeholder="Filter by host..."
            value={hostFilter}
            onChange={(e) => setHostFilter(e.target.value)}
            style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          />
        </div>
      <DataTable
        rows={timeline}
        loading={loading}
        defaultSort={{ key: "at", dir: "desc" }}
        columns={[
          { key: "at", label: "Time" },
          { key: "source", label: "Source" },
          { key: "app", label: "App" },
          { key: "host", label: "Host" },
          { key: "summary", label: "Summary" },
        ]}
      />
    </ViewFrame>
  );
}
