import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { MaintenanceView } from "../maintenance/MaintenanceView";
import { labelFor } from "../../shared/labels";

interface TimelineItem extends Record<string, unknown> {
  source: string;
  at: string;
  app: string | null;
  component: string | null;
  host: string | null;
  summary: string;
}

export function ChangesView() {
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = searchParams.get("tab") === "maintenance" ? "maintenance" : "changes";
  const qFilter = searchParams.get("q")?.trim().toLowerCase() ?? "";
  const [appFilter, setAppFilter] = useState("");
  const [hostFilter, setHostFilter] = useState("");

  const params = new URLSearchParams();
  if (appFilter) params.set("app", appFilter);
  if (hostFilter) params.set("host", hostFilter);
  const { data, error, loading } = useApi<{ timeline?: TimelineItem[]; changes?: Array<Record<string, unknown>> }>(
    `/api/changes?${params.toString()}`,
    { keepPreviousData: true }
  );

  const rawTimeline: TimelineItem[] = data
    ? Array.isArray(data.timeline)
      ? data.timeline
      : (data.changes ?? []).map((c) => ({
          source: "servicenow",
          at: String(c.closed_at ?? c.planned_start ?? ""),
          app: null,
          component: String(c.ci ?? ""),
          host: null,
          summary: `${c.number}: ${c.short_description} (${labelFor("change_state", String(c.state ?? ""))})`,
        }))
    : [];
  const timeline = qFilter
    ? rawTimeline.filter((t) => t.summary.toLowerCase().includes(qFilter) || (t.component ?? "").toLowerCase().includes(qFilter))
    : rawTimeline;

  return (
    <ViewFrame
      title="Changes & maintenance"
      loading={tab === "changes" && loading && !data}
      error={tab === "changes" ? error : null}
      actions={
        <div role="tablist" style={{ display: "inline-flex", border: "1px solid var(--line)", borderRadius: 6, overflow: "hidden" }}>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "changes"}
            onClick={() => setSearchParams((prev) => { const n = new URLSearchParams(prev); n.delete("tab"); return n; })}
            style={{
              padding: "5px 12px",
              fontSize: 12,
              border: "none",
              cursor: "pointer",
              background: tab === "changes" ? "var(--brand)" : "var(--panel)",
              color: tab === "changes" ? "var(--brand-ink)" : "var(--text)",
              fontWeight: tab === "changes" ? 600 : 400,
            }}
          >
            Changes
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "maintenance"}
            onClick={() => setSearchParams((prev) => { const n = new URLSearchParams(prev); n.set("tab", "maintenance"); return n; })}
            style={{
              padding: "5px 12px",
              fontSize: 12,
              border: "none",
              borderLeft: "1px solid var(--line)",
              cursor: "pointer",
              background: tab === "maintenance" ? "var(--brand)" : "var(--panel)",
              color: tab === "maintenance" ? "var(--brand-ink)" : "var(--text)",
              fontWeight: tab === "maintenance" ? 600 : 400,
            }}
          >
            Maintenance windows
          </button>
        </div>
      }
    >
      {tab === "maintenance" ? (
        <MaintenanceView embedded />
      ) : (
        <>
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
        </>
      )}
    </ViewFrame>
  );
}
