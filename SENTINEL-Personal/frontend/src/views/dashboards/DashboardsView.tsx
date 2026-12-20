import { useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { readApiError, useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle } from "../../shared/styles";

interface DashboardRow extends Record<string, unknown> {
  id: string;
  title: string;
  owner: string;
  shared: boolean;
  panels: unknown[];
}

/** List of dashboards with creation form. */
export function DashboardsView() {
  const { data, error, loading, reload } = useApi<{ dashboards?: DashboardRow[] }>("/api/dashboards");
  const [showNew, setShowNew] = useState(false);
  const canCreate = useRole().atLeast("operator");
  const [title, setTitle] = useState("");
  const [shared, setShared] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  async function createDashboard() {
    setFormError(null);
    const r = await apiFetch("/api/dashboards", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: title.trim(), shared, panels: [] }),
    });
    if (!r.ok) {
      setFormError(await readApiError(r));
      return;
    }
    setTitle("");
    setShared(false);
    setShowNew(false);
    reload();
  }

  const rows = data?.dashboards ?? [];

  return (
    <ViewFrame
      title="Dashboards"
      loading={loading && !data}
      error={error ?? formError}
      actions={
        canCreate && <button
          type="button"
          onClick={() => setShowNew((v) => !v)}
          style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          New dashboard
        </button>
      }
    >
      {showNew && (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
            Title
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              style={inputStyle}
            />
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
            <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} />
            Shared
          </label>
          <button
            type="button"
            onClick={() => void createDashboard()}
            style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
          >
            Create
          </button>
        </div>
      )}

      {rows.length === 0 && !loading ? (
        <EmptyState message="No dashboards yet. Click New dashboard to create one." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={rows}
            columns={[
              {
                key: "title",
                label: "Title",
                render: (d) => (
                  <Link to={`/dashboards/${encodeURIComponent(d.id)}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                    {d.title}
                  </Link>
                ),
              },
              { key: "owner", label: "Owner" },
              { key: "shared", label: "Shared", render: (d) => (d.shared ? "Yes" : "No") },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
