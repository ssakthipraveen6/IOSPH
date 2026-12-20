import { useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { readApiError, useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";

interface WindowRow extends Record<string, unknown> {
  id: string;
  scope?: Record<string, string>;
  reason: string;
  start: string;
  end: string | null;
  created_by: string;
}

function isActive(w: WindowRow): boolean {
  const now = Date.now();
  const s = Date.parse(w.start);
  const e = w.end ? Date.parse(w.end) : Number.MAX_SAFE_INTEGER;
  return !Number.isNaN(s) && s <= now && now <= e;
}

/** Maintenance windows list with creation form and active-first ordering. */
export function MaintenanceView({ embedded = false }: { embedded?: boolean }) {
  const { data, error, loading, reload } = useApi<{ windows?: WindowRow[] }>("/api/maintenance");
  const [showForm, setShowForm] = useState(false);
  const canEdit = useRole().atLeast("operator");
  const [scopeTarget, setScopeTarget] = useState("");
  const [start, setStart] = useState(() => new Date().toISOString().slice(0, 16));
  const [end, setEnd] = useState(() => new Date(Date.now() + 3600_000).toISOString().slice(0, 16));
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  async function createWindow() {
    setFormError(null);
    const scope = scopeTarget.includes("/") ? { component: scopeTarget.trim() } : { app: scopeTarget.trim() };
    const r = await apiFetch("/api/maintenance", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scope,
        start: new Date(start).toISOString(),
        end: new Date(end).toISOString(),
        reason: reason.trim(),
      }),
    });
    if (!r.ok) {
      setFormError(await readApiError(r));
      return;
    }
    setShowForm(false);
    setScopeTarget("");
    setReason("");
    reload();
  }

  const windows = [...(data?.windows ?? [])].sort((a, b) => Number(isActive(b)) - Number(isActive(a)));

  const body = (
    <>
      {embedded && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          {formError && <span role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{formError}</span>}
          {canEdit && <button
            type="button"
            onClick={() => setShowForm((v) => !v)}
            style={{ marginLeft: "auto", padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            New window
          </button>}
        </div>
      )}
      {showForm && canEdit && (
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            App or component
            <input value={scopeTarget} onChange={(e) => setScopeTarget(e.target.value)} placeholder="jenkins or jenkins/db" style={{ padding: "6px 8px" }} />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Start
            <input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} style={{ padding: "6px 8px" }} />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            End
            <input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} style={{ padding: "6px 8px" }} />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Reason
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Patching" style={{ padding: "6px 8px" }} />
          </label>
          <button
            type="button"
            onClick={() => void createWindow()}
            style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
          >
            Create
          </button>
        </div>
      )}

      {windows.length === 0 && !loading ? (
        <EmptyState message="No maintenance windows scheduled." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={windows}
            columns={[
              {
                key: "scope",
                label: "Scope",
                render: (w) => (w.scope ? Object.values(w.scope).join(", ") : "—"),
              },
              { key: "reason", label: "Reason" },
              { key: "start", label: "Start" },
              { key: "end", label: "End", render: (w) => w.end ?? "—" },
              { key: "created_by", label: "Created by" },
            ]}
          />
        </div>
      )}
    </>
  );

  if (embedded) return body;

  return (
    <ViewFrame
      title="Maintenance windows"
      loading={loading && !data}
      error={error ?? formError}
      actions={
        canEdit && <button
          type="button"
          onClick={() => setShowForm((v) => !v)}
          style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          New window
        </button>
      }
    >
      {body}
    </ViewFrame>
  );
}
