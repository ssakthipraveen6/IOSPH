import { useContext, useState } from "react";
import { QueryClientContext, useInfiniteQuery } from "@tanstack/react-query";
import { apiFetch, getEnv } from "../../api/client";
import { queryClient as defaultQueryClient } from "../../api/queryClient";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { Skeleton } from "../../shared/Skeleton";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle } from "../../shared/styles";
import { extractAuditDiff } from "./auditDiff";
import { labelFor } from "../../shared/labels";

interface MeResponse {
  user?: {
    username: string;
    display_name?: string;
    role: string;
    environments?: string[];
  };
}

interface AuditEventRow extends Record<string, unknown> {
  id: number;
  at: string;
  actor: string;
  action: string;
  target: string;
  detail: Record<string, unknown> | null;
}

interface ViewUsageByView extends Record<string, unknown> {
  view_id: string;
  opens: number;
  unique_users: number;
  last_opened_at: string;
}

interface ViewUsageByUser extends Record<string, unknown> {
  username: string;
  opens: number;
  views: number;
  last_opened_at: string;
}

interface ViewUsageByUV extends Record<string, unknown> {
  username: string;
  view_id: string;
  opens: number;
  last_opened_at: string;
}

interface ViewUsageResponse {
  days: number;
  active_users: number;
  total_opens: number;
  by_view: ViewUsageByView[];
  by_user: ViewUsageByUser[];
  by_user_view: ViewUsageByUV[];
}

function buildAuditQuery(actor: string, action: string, since: string, until: string): string {
  const params = new URLSearchParams();
  if (actor.trim()) params.set("actor", actor.trim());
  if (action.trim()) params.set("action", action.trim());
  if (since.trim()) params.set("since", since.trim());
  if (until.trim()) params.set("until", until.trim());
  const qs = params.toString();
  return qs ? `/api/audit?${qs}` : "/api/audit";
}

/** Current user identity/roles, filterable audit event log, and view usage analytics. */
export function AccessAuditView() {
  const me = useApi<MeResponse>("/api/auth/me");
  const ctxClient = useContext(QueryClientContext);
  const client = ctxClient ?? defaultQueryClient;
  const env = getEnv();
  const [tab, setTab] = useState<"audit" | "usage">("audit");
  const [usageDays, setUsageDays] = useState(30);
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [submitted, setSubmitted] = useState({ actor: "", action: "", since: "", until: "" });

  const usage = useApi<ViewUsageResponse>(tab === "usage" ? `/api/audit/usage?days=${usageDays}` : null);

  const audit = useInfiniteQuery<{ events: AuditEventRow[] }, Error>(
    {
      queryKey: ["api", env, "/api/audit", submitted],
      initialPageParam: submitted.until,
      queryFn: async ({ pageParam }) => {
        const url = buildAuditQuery(submitted.actor, submitted.action, submitted.since, String(pageParam ?? ""));
        const r = await apiFetch(url);
        if (!r.ok) {
          throw new Error(await readApiError(r));
        }
        const d = (await r.json()) as { events?: AuditEventRow[] };
        return { events: d.events ?? [] };
      },
      getNextPageParam: (lastPage) => {
        if (!lastPage.events.length) return undefined;
        return lastPage.events[lastPage.events.length - 1].at;
      },
    },
    client
  );

  const events: AuditEventRow[] = [];
  const seenIds = new Set<number>();
  for (const page of audit.data?.pages ?? []) {
    for (const ev of page.events) {
      if (!seenIds.has(ev.id)) {
        seenIds.add(ev.id);
        events.push(ev);
      }
    }
  }

  function applyFilters() {
    const next = { actor, action, since, until };
    if (
      next.actor === submitted.actor &&
      next.action === submitted.action &&
      next.since === submitted.since &&
      next.until === submitted.until
    ) {
      void audit.refetch();
    } else {
      setSubmitted(next);
    }
  }

  function loadMore() {
    if (events.length === 0) return;
    void audit.fetchNextPage();
  }

  const user = me.data?.user;

  return (
    <ViewFrame
      title="Access & audit"
      error={me.error ?? (tab === "audit" ? (audit.error ? audit.error.message : null) : usage.error)}
      actions={
        <div role="tablist" style={{ display: "inline-flex", border: "1px solid var(--line)", borderRadius: 6, overflow: "hidden" }}>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "audit"}
            onClick={() => setTab("audit")}
            style={{
              padding: "5px 12px",
              fontSize: 12,
              border: "none",
              cursor: "pointer",
              background: tab === "audit" ? "var(--brand)" : "var(--panel)",
              color: tab === "audit" ? "var(--brand-ink)" : "var(--text)",
              fontWeight: tab === "audit" ? 600 : 400,
            }}
          >
            Audit log
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "usage"}
            onClick={() => setTab("usage")}
            style={{
              padding: "5px 12px",
              fontSize: 12,
              border: "none",
              borderLeft: "1px solid var(--line)",
              cursor: "pointer",
              background: tab === "usage" ? "var(--brand)" : "var(--panel)",
              color: tab === "usage" ? "var(--brand-ink)" : "var(--text)",
              fontWeight: tab === "usage" ? 600 : 400,
            }}
          >
            Usage
          </button>
        </div>
      }
    >
      <div
        style={{
          background: "var(--panel)",
          border: "1px solid var(--line)",
          borderRadius: 8,
          padding: 12,
          display: "flex",
          flexDirection: "column",
          gap: 6,
          fontSize: 13,
        }}
      >
        <div style={{ fontWeight: 700 }}>Who am I</div>
        {user ? (
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            <span>
              User: <strong>{user.username}</strong>
            </span>
            <span>
              Role: <strong>{labelFor("role", user.role)}</strong>
            </span>
            <span>
              Environments: <strong>{user.environments?.join(", ") || "none"}</strong>
            </span>
          </div>
        ) : (
          <Skeleton width={240} height={18} />
        )}
        <div style={{ color: "var(--muted)", fontSize: 12 }}>
          Roles come from AD groups set in <code>sentinel.env</code>.
        </div>
      </div>

      {tab === "usage" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ fontSize: 12, color: "var(--muted)" }}>Window:</span>
            {[7, 30, 90].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setUsageDays(d)}
                style={{
                  ...inputStyle,
                  cursor: "pointer",
                  background: usageDays === d ? "var(--brand)" : "var(--panel)",
                  color: usageDays === d ? "#fff" : "var(--text)",
                  fontWeight: usageDays === d ? 700 : 400,
                }}
              >
                {d}d
              </button>
            ))}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 10 }}>
            <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 11, color: "var(--muted)" }}>Active users ({usageDays}d)</div>
              <div style={{ fontSize: 22, fontWeight: 700 }}>{usage.data?.active_users ?? "—"}</div>
            </div>
            <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 11, color: "var(--muted)" }}>Total view opens ({usageDays}d)</div>
              <div style={{ fontSize: 22, fontWeight: 700 }}>{usage.data?.total_opens ?? "—"}</div>
            </div>
            <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
              <div style={{ fontSize: 11, color: "var(--muted)" }}>Distinct views used</div>
              <div style={{ fontSize: 22, fontWeight: 700 }}>{usage.data?.by_view.length ?? "—"}</div>
            </div>
          </div>

          {!usage.loading && (usage.data?.total_opens ?? 0) === 0 ? (
            <EmptyState message="No view usage recorded yet in this window. Opens are tracked automatically as users navigate." />
          ) : (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, alignItems: "start" }}>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <h3 style={{ margin: 0, fontSize: 14 }}>Most-used views</h3>
                  <DataTable
                    rows={usage.data?.by_view ?? []}
                    loading={usage.loading}
                    defaultSort={{ key: "opens", dir: "desc" }}
                    columns={[
                      { key: "view_id", label: "View" },
                      { key: "opens", label: "Opens" },
                      { key: "unique_users", label: "Users" },
                      { key: "last_opened_at", label: "Last opened" },
                    ]}
                  />
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <h3 style={{ margin: 0, fontSize: 14 }}>Users</h3>
                  <DataTable
                    rows={usage.data?.by_user ?? []}
                    loading={usage.loading}
                    defaultSort={{ key: "opens", dir: "desc" }}
                    columns={[
                      { key: "username", label: "User" },
                      { key: "opens", label: "Opens" },
                      { key: "views", label: "Views" },
                      { key: "last_opened_at", label: "Last seen" },
                    ]}
                  />
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <h3 style={{ margin: 0, fontSize: 14 }}>User × view breakdown</h3>
                <DataTable
                  rows={usage.data?.by_user_view ?? []}
                  loading={usage.loading}
                  defaultSort={{ key: "opens", dir: "desc" }}
                  columns={[
                    { key: "username", label: "User" },
                    { key: "view_id", label: "View" },
                    { key: "opens", label: "Opens" },
                    { key: "last_opened_at", label: "Last opened" },
                  ]}
                />
              </div>
            </>
          )}
        </div>
      ) : (
        <>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Actor
              <input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="username" style={inputStyle} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Action prefix
              <input value={action} onChange={(e) => setAction(e.target.value)} placeholder="fix_action." style={inputStyle} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Since
              <input value={since} onChange={(e) => setSince(e.target.value)} placeholder="ISO timestamp" style={inputStyle} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Until
              <input value={until} onChange={(e) => setUntil(e.target.value)} placeholder="ISO timestamp" style={inputStyle} />
            </label>
            <button
              type="button"
              onClick={applyFilters}
              style={{ ...inputStyle, background: "var(--brand)", color: "#fff", border: "none", cursor: "pointer" }}
            >
              Apply filters
            </button>
          </div>

          {events.length === 0 && !audit.isPending ? (
            <EmptyState message="No audit events match the current filters." />
          ) : (
            <div style={{ overflowX: "auto" }}>
              <DataTable
                rows={events}
                defaultSort={{ key: "at", dir: "desc" }}
                columns={[
                  { key: "at", label: "Time" },
                  { key: "actor", label: "Actor" },
                  { key: "action", label: "Action" },
                  { key: "target", label: "Target" },
                  {
                    key: "detail",
                    label: "Detail",
                    render: (r) => {
                      const diffs = extractAuditDiff(r.detail);
                      if (diffs.length > 0) {
                        return (
                          <div style={{ display: "flex", flexDirection: "column", gap: 2, fontSize: 11 }}>
                            {diffs.map((d) => (
                              <span key={d.field}>
                                <strong>{d.field}:</strong>{" "}
                                <span style={{ color: "var(--muted)" }}>{JSON.stringify(d.before)}</span>
                                {" → "}
                                <span>{JSON.stringify(d.after)}</span>
                              </span>
                            ))}
                          </div>
                        );
                      }
                      return <code style={{ fontSize: 11 }}>{r.detail ? JSON.stringify(r.detail) : "—"}</code>;
                    },
                  },
                ]}
              />
            </div>
          )}

          {events.length > 0 && (
            <button
              type="button"
              onClick={() => void loadMore()}
              style={{ ...inputStyle, alignSelf: "flex-start", cursor: "pointer" }}
            >
              Load more
            </button>
          )}
        </>
      )}
    </ViewFrame>
  );
}
