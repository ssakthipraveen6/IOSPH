import { useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { readApiError, useApi } from "../../shared/useApi";
import { useFixRun } from "../../shared/useFixRun";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";
import { labelFor } from "../../shared/labels";

interface CatalogueAction extends Record<string, unknown> {
  component_id: string;
  app: string;
  action_id: string;
  title: string;
  type: string;
  risk: string;
  target: string;
  /** false for entries of action-templates.yaml: they run only when an app's fix action references them. */
  requestable?: boolean;
}

interface FixApprovalRow extends Record<string, unknown> {
  id: string;
  kind: string;
  requested_by: string;
  state: string;
  risk: string | null;
  subject?: Record<string, unknown>;
  approvals?: Array<{ by: string; role: string }>;
}

/** Catalogue of allowed fix actions, request submission and recent fix-action requests. */
export function FixActionsView() {
  const catalogue = useApi<{ actions?: CatalogueAction[] }>("/api/actions/catalogue");
  const approvals = useApi<{ requests?: FixApprovalRow[] }>("/api/approvals");
  const [notice, setNotice] = useState<string | null>(null);
  const [reqError, setReqError] = useState<string | null>(null);
  const { runOutputs, runError, runFix } = useFixRun(() => approvals.reload());
  const me = useApi<{ user?: { username: string; role: string } }>("/api/auth/me");
  const isAdmin = me.data?.user?.role === "admin";
  const canAct = useRole().atLeast("operator");

  async function resetLimit(componentId: string, actionId: string) {
    setNotice(null);
    setReqError(null);
    const r = await apiFetch("/api/actions/breaker/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ component_id: componentId, action_id: actionId }),
    });
    if (!r.ok) {
      setReqError(await readApiError(r));
      return;
    }
    setNotice(`Run limit reset for ${actionId} on ${componentId}. It can run again now.`);
  }

  async function requestFix(componentId: string, actionId: string) {
    setNotice(null);
    setReqError(null);
    const r = await apiFetch("/api/actions/request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ component_id: componentId, action_id: actionId }),
    });
    if (!r.ok) {
      setReqError(await readApiError(r));
      return;
    }
    const body = (await r.json().catch(() => ({}))) as { duplicate?: boolean };
    setNotice(body.duplicate ? "This action already has an open request; see below." : "Request sent for approval.");
    approvals.reload();
  }

  const actions = catalogue.data?.actions ?? [];
  const fixRequests = (approvals.data?.requests ?? []).filter((r) => r.kind === "fix_action");
  const loadError = catalogue.error ?? approvals.error ?? reqError ?? (runError ? runError.text : null);

  return (
    <ViewFrame
      title="Fix actions"
      loading={catalogue.loading && !catalogue.data}
      error={loadError}
    >
      {notice && (
        <div role="status" style={{ color: "var(--ok)", fontSize: 13 }}>
          {notice}
        </div>
      )}

      {actions.length === 0 && !catalogue.loading ? (
        <EmptyState message="No fix actions configured. Add fix_actions to an app YAML and reference them on a component." />
      ) : (
        <DataTable
          rows={actions}
          columns={[
            { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
            {
              key: "component_id",
              label: "Component",
              render: (r) =>
                r.requestable === false ? <span>Template library</span> : <EntityLink kind="component" id={r.component_id} />,
            },
            { key: "title", label: "Action" },
            { key: "risk", label: "Risk" },
            {
              key: "action_id",
              label: "",
              render: (r) =>
                !canAct ? (
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>Operator role needed</span>
                ) : r.requestable === false ? (
                  <span style={{ fontSize: 12, color: "var(--muted)" }} title="Add template: <id> and params to a fix action in the app YAML">
                    Template, used from app YAML
                  </span>
                ) : (
                <button
                  type="button"
                  onClick={() => void requestFix(r.component_id, r.action_id)}
                  style={{
                    padding: "4px 10px",
                    borderRadius: 4,
                    border: "1px solid var(--line)",
                    background: "var(--panel)",
                    color: "var(--text)",
                    cursor: "pointer",
                  }}
                >
                  Request
                </button>
              ),
            },
          ]}
        />
      )}

      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>My and recent requests</h3>
      {fixRequests.length === 0 ? (
        <div style={{ color: "var(--muted)", fontSize: 13 }}>No fix-action requests yet.</div>
      ) : (
        <DataTable
          rows={fixRequests}
          columns={[
            {
              key: "subject",
              label: "Action",
              render: (r) => {
                const s = r.subject ?? {};
                const comp = typeof s.component_id === "string" ? s.component_id : "";
                const actId = typeof s.action_id === "string" ? s.action_id : "";
                return (
                  <span>
                    <code>{actId}</code> on {comp ? <EntityLink kind="component" id={comp} /> : "—"}
                  </span>
                );
              },
            },
            { key: "requested_by", label: "Requested by" },
            { key: "state", label: "State" },
            {
              key: "approvals",
              label: "Approvals",
              render: (r) =>
                r.approvals && r.approvals.length > 0
                  ? r.approvals.map((a) => `${a.by} (${labelFor("role", a.role)})`).join(", ")
                  : "none",
            },
            {
              key: "id",
              label: "Run",
              render: (r) => {
                const out = runOutputs[r.id];
                return (
                  <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    {canAct && r.state === "approved" && (
                      <button
                        type="button"
                        onClick={() => void runFix(r.id)}
                        style={{
                          padding: "4px 10px",
                          borderRadius: 4,
                          border: "1px solid var(--line)",
                          background: "var(--panel)",
                          color: "var(--text)",
                          cursor: "pointer",
                          alignSelf: "flex-start",
                        }}
                      >
                        Run
                      </button>
                    )}
                    {isAdmin && runError?.id === r.id && runError.text.includes("Too many runs") && (
                      <button
                        type="button"
                        onClick={() =>
                          void resetLimit(String(r.subject?.component_id ?? ""), String(r.subject?.action_id ?? ""))
                        }
                        style={{
                          padding: "4px 10px",
                          borderRadius: 4,
                          border: "1px solid var(--line)",
                          background: "var(--panel)",
                          color: "var(--text)",
                          cursor: "pointer",
                          alignSelf: "flex-start",
                        }}
                      >
                        Reset run limit
                      </button>
                    )}
                    {out && (
                      <span style={{ fontSize: 12, color: "var(--muted)" }}>
                        {labelFor("approval_state", out.state)}
                        {out.output_tail ? `: ${out.output_tail}` : ""}
                      </span>
                    )}
                  </div>
                );
              },
            },
          ]}
        />
      )}
    </ViewFrame>
  );
}
