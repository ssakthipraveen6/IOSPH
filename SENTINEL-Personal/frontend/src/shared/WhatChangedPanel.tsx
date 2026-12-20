import { useApi } from "./useApi";
import { formatTime } from "./time";
import { Skeleton } from "./Skeleton";

export interface WhatChangedItem {
  source: "servicenow" | "maintenance" | "host_file" | "fix_action" | "new_link" | string;
  at: string | null;
  component: string | null;
  host: string | null;
  title: string;
  detail: string;
  ref: string;
}

interface WhatChangedPayload {
  app: string;
  hours: number;
  items: WhatChangedItem[];
  counts: Record<string, number>;
}

const SOURCE_LABEL: Record<string, string> = {
  servicenow: "ServiceNow",
  maintenance: "Maintenance",
  host_file: "File change",
  fix_action: "Fix action",
  new_link: "New link",
};

/** What changed for an app (or one of its components or hosts) in the last N hours. */
export function WhatChangedPanel({
  app,
  component,
  host,
  hours = 24,
  limit = 8,
}: {
  app: string;
  component?: string | null;
  host?: string | null;
  hours?: number;
  limit?: number;
}) {
  const qs = new URLSearchParams({ hours: String(hours) });
  if (component) qs.set("component", component);
  if (host) qs.set("host", host);
  const { data, loading, error } = useApi<WhatChangedPayload>(
    `/api/apps/${encodeURIComponent(app)}/what-changed?${qs.toString()}`
  );
  const items = data?.items ?? [];
  return (
    <section data-testid="what-changed" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ fontSize: 12.5, fontWeight: 700 }}>
        What changed (last {hours} h){data ? ` · ${items.length}` : ""}
      </div>
      {loading && !data && <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={40} radius={8} /></div>}
      {error && <div style={{ fontSize: 12, color: "var(--crit)" }}>Could not load changes</div>}
      {data && items.length === 0 && (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>Nothing changed in the last {hours} hours.</div>
      )}
      {items.slice(0, limit).map((it) => (
        <div
          key={`${it.source}-${it.ref}`}
          style={{ fontSize: 12, borderLeft: "3px solid var(--brand)", padding: "3px 8px", background: "var(--panel)", borderRadius: 4 }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
            <strong>{SOURCE_LABEL[it.source] ?? it.source}</strong>
            <span style={{ color: "var(--muted)" }}>
              {it.at ? formatTime(it.at, "short") : ""}
            </span>
          </div>
          <div>{it.title}</div>
          {it.detail && <div style={{ color: "var(--muted)" }}>{it.detail}</div>}
        </div>
      ))}
      {items.length > limit && (
        <div style={{ fontSize: 11.5, color: "var(--muted)" }}>and {items.length - limit} more (see Changes & maintenance)</div>
      )}
    </section>
  );
}
