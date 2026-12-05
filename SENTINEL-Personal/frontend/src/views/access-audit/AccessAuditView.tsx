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

function buildAuditQuery(actor: string, action: string, since: string, until: string): string {
  const params = new URLSearchParams();
  if (actor.trim()) params.set("actor", actor.trim());
  if (action.trim()) params.set("action", action.trim());
  if (since.trim()) params.set("since", since.trim());
  if (until.trim()) params.set("until", until.trim());
  const qs = params.toString();
  return qs ? `/api/audit?${qs}` : "/api/audit";
}

/** Current user identity/roles and filterable audit event log. */
export function AccessAuditView() {
  const me = useApi<MeResponse>("/api/auth/me");
  const ctxClient = useContext(QueryClientContext);
  const client = ctxClient ?? defaultQueryClient;
  const env = getEnv();
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [submitted, setSubmitted] = useState({ actor: "", action: "", since: "", until: "" });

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
      error={me.error ?? (audit.error ? audit.error.message : null)}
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
              Role: <strong>{user.role}</strong>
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
                render: (r) => (
                  <code style={{ fontSize: 11 }}>{r.detail ? JSON.stringify(r.detail) : "—"}</code>
                ),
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
    </ViewFrame>
  );
}
