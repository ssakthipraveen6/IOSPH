import { useState } from "react";
import { apiFetch } from "../../api/client";
import { Skeleton } from "../../shared/Skeleton";
import { useApi } from "../../shared/useApi";
import { useFixRun } from "../../shared/useFixRun";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";
import { labelFor } from "../../shared/labels";

interface ReqItem {
  id: string;
  kind: string;
  requested_by: string;
  state: string;
  priority: number | null;
  risk: string | null;
  subject?: Record<string, unknown>;
  approvals?: Array<{ by: string; role: string }>;
  needed_roles?: string[];
}

function subjectDraft(r: ReqItem): Record<string, unknown> | undefined {
  const owner = r.subject?.owner;
  return owner && typeof owner === "object" ? (owner as Record<string, unknown>) : undefined;
}

// One line that tells the reviewer what they are approving.
function RequestSummary({ r }: { r: ReqItem }) {
  const s = r.subject ?? {};
  let text = "";
  if (r.kind === "incident") {
    const owner = subjectDraft(r) ?? {};
    const parts = [
      typeof s.short_description === "string" ? s.short_description : "",
      r.priority ? `P${r.priority}` : "",
      typeof s.cmdb_ci === "string" ? `CI ${s.cmdb_ci}` : "",
      typeof owner.assignment_group === "string" ? `owner team ${owner.assignment_group}` : "",
    ];
    text = parts.filter(Boolean).join(" · ");
  } else if (r.kind === "fix_action") {
    const parts = [
      typeof s.action_id === "string" ? `Run "${s.action_id}"` : "",
      typeof s.component_id === "string" ? `on ${s.component_id}` : "",
      r.risk ? `risk ${r.risk}` : "",
    ];
    text = parts.filter(Boolean).join(" ");
  }
  return text ? <div style={{ fontSize: 13, marginTop: 2 }}>{text}</div> : null;
}

const VERIFY_TEXT: Record<string, string> = {
  pending: "Checking recovery…",
  verified: "Recovered after the fix",
  not_recovered: "Did not recover after the fix",
  unknown: "Recovery could not be checked",
};

// Rollback note and recovery check result of a fix action (final plan E2.1).
export function FixFollowUp({ r }: { r: ReqItem }) {
  if (r.kind !== "fix_action") return null;
  const s = r.subject ?? {};
  const rollback = typeof s.rollback === "string" ? s.rollback : "";
  const v = s.verify && typeof s.verify === "object" ? (s.verify as Record<string, unknown>) : null;
  const state = v && typeof v.state === "string" ? v.state : "";
  const bad = state === "not_recovered" || state === "unknown";
  if (!rollback && !state) return null;
  return (
    <div style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 2 }}>
      {rollback && <div style={{ color: "var(--muted)" }}>If it goes wrong: {rollback}</div>}
      {state && (
        <div data-testid="fix-verify" style={{ color: bad ? "var(--crit)" : state === "verified" ? "var(--ok)" : "var(--muted)" }}>
          {VERIFY_TEXT[state] ?? state}
          {typeof v?.detail === "string" && v.detail ? ` (${v.detail})` : ""}
        </div>
      )}
    </div>
  );
}

export function ApprovalsView() {
  const { data, error, loading, reload } = useApi<{ requests?: ReqItem[] }>("/api/approvals");
  const [stateFilter, setStateFilter] = useState("all");
  const allItems = data?.requests ?? [];
  const items = stateFilter === "all" ? allItems : allItems.filter((r) => r.state === stateFilter);
  const [reasonBox, setReasonBox] = useState<{ id: string; action: "reject" | "override"; text: string } | null>(null);
  const [actionError, setActionError] = useState<{ id: string; text: string } | null>(null);

  const canAct = useRole().atLeast("operator");
  const { runOutputs, runError, runFix } = useFixRun(() => {
    reload();
  });

  async function act(id: string, action: "approve" | "reject" | "override", reason = "") {
    setActionError(null);
    const r = await apiFetch(`/api/approvals/${id}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(action === "approve" ? {} : { reason }),
    });
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      setActionError({ id, text: body.detail ?? `Could not ${action} (HTTP ${r.status})` });
      return;
    }
    setReasonBox(null);
    reload();
  }

  return (
    <ViewFrame
      title="Approvals"
      loading={loading && !data}
      error={error}
      actions={
        <select
          aria-label="Filter by state"
          value={stateFilter}
          onChange={(e) => setStateFilter(e.target.value)}
          style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
        >
          <option value="all">All states</option>
          <option value="pending">Pending</option>
          <option value="approved">Approved</option>
          <option value="rejected">Rejected</option>
        </select>
      }
    >
      {loading && !data ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <Skeleton width="100%" height={72} radius={8} />
          <Skeleton width="100%" height={72} radius={8} />
        </div>
      ) : items.length === 0 ? (
        <div data-testid="empty-state" style={{ color: "var(--muted)", fontSize: 13 }}>No pending approvals.</div>
      ) : (
        items.map((r) => (
          <div
            key={r.id}
            style={{
              background: "var(--panel)",
              border: "1px solid var(--line)",
              borderRadius: 8,
              padding: 12,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <strong>{labelFor("request_kind", r.kind)}</strong> by {r.requested_by} — <span style={{ color: "var(--muted)" }}>{labelFor("approval_state", r.state)}</span>
                {typeof r.subject?.incident_number === "string" && (
                  <span style={{ marginLeft: 8, color: "var(--muted)" }}>({r.subject.incident_number})</span>
                )}
                <RequestSummary r={r} />
                {(r.approvals?.length || r.needed_roles?.length) ? (
                  <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>
                    Approved: {r.approvals?.map((a) => `${a.by} (${labelFor("role", a.role)})`).join(", ") || "none"}
                    {r.needed_roles && r.needed_roles.length > (r.approvals?.length ?? 0)
                      ? ` | Needed: ${r.needed_roles.slice(r.approvals?.length ?? 0).join(", ")}`
                      : ""}
                  </div>
                ) : null}
              </div>
              {canAct && r.state === "pending" && (
                <div style={{ display: "flex", gap: 8 }}>
                  <button type="button" onClick={() => void act(r.id, "approve")}>Approve</button>
                  <button type="button" onClick={() => setReasonBox({ id: r.id, action: "reject", text: "" })}>Reject</button>
                  <button type="button" onClick={() => setReasonBox({ id: r.id, action: "override", text: "" })}>Emergency override</button>
                </div>
              )}
              {canAct && r.state === "approved" && r.kind === "fix_action" && (
                <button type="button" onClick={() => void runFix(r.id)}>Run</button>
              )}
            </div>
            {reasonBox?.id === r.id && (
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  type="text"
                  placeholder="Reason (min 10 characters)"
                  value={reasonBox.text}
                  onChange={(e) => setReasonBox({ ...reasonBox, text: e.target.value })}
                  style={{ flex: 1, padding: "4px 8px" }}
                />
                <button
                  type="button"
                  disabled={reasonBox.text.trim().length < 10}
                  onClick={() => void act(r.id, reasonBox.action, reasonBox.text.trim())}
                >
                  Confirm {reasonBox.action}
                </button>
                <button type="button" onClick={() => setReasonBox(null)}>Cancel</button>
              </div>
            )}
            <FixFollowUp r={r} />
            {runError?.id === r.id && (
              <div role="alert" style={{ color: "var(--crit)", fontSize: 12 }}>Run failed: {runError.text}</div>
            )}
            {actionError?.id === r.id && (
              <div style={{ color: "var(--crit)", fontSize: 12 }}>{actionError.text}</div>
            )}
            {r.kind === "incident" && typeof subjectDraft(r)?.description === "string" && (
              <details style={{ fontSize: 12 }}>
                <summary style={{ cursor: "pointer", color: "var(--muted)" }}>Incident text that will be sent</summary>
                <pre style={{ margin: "6px 0 0", whiteSpace: "pre-wrap", background: "var(--bg)", padding: 8, borderRadius: 4 }}>
                  {String(subjectDraft(r)?.description)}
                </pre>
              </details>
            )}
            {runOutputs[r.id] && (
              <pre style={{ margin: 0, fontSize: 12, background: "var(--bg)", padding: 8, borderRadius: 4 }}>
                {runOutputs[r.id].state}: {runOutputs[r.id].output_tail}
              </pre>
            )}
          </div>
        ))
      )}
    </ViewFrame>
  );
}
