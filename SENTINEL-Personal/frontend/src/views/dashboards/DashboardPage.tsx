import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { StatTile } from "../../shared/StatTile";
import { TimeSeries } from "../../shared/TimeSeries";
import { readApiError, useApi } from "../../shared/useApi";
import { useTimeRange } from "../../shared/useTimeRange";
import { ViewFrame } from "../../shared/ViewFrame";

interface PanelSpec {
  title: string;
  queries: string[];
  kind: "line" | "stat" | "table";
  unit: string;
}

interface DashboardItem {
  id: string;
  title: string;
  owner: string;
  shared: boolean;
  panels: PanelSpec[];
}

interface QuerySeries {
  labels: Record<string, string>;
  points: [number, number][];
}

function PanelCard({ panel, from, to }: { panel: PanelSpec; from: Date; to: Date }) {
  const q = panel.queries[0] ?? "";
  const qs = q
    ? `/api/metrics/query?${new URLSearchParams({ q, from: from.toISOString(), to: to.toISOString() }).toString()}`
    : null;
  const { data } = useApi<{ results?: Array<{ series: QuerySeries[] }> }>(qs, [from.toISOString(), to.toISOString()]);
  const series = data?.results?.[0]?.series ?? [];

  if (panel.kind === "stat") {
    const firstPts = series[0]?.points ?? [];
    const last = firstPts.length > 0 ? firstPts[firstPts.length - 1][1] : null;
    return <StatTile label={panel.title} value={last !== null ? `${last}${panel.unit ? ` ${panel.unit}` : ""}` : "No data"} />;
  }

  if (panel.kind === "table") {
    const rows = series.map((s) => ({
      series: Object.entries(s.labels).map(([k, v]) => `${k}=${v}`).join(", ") || q,
      value: s.points.length > 0 ? s.points[s.points.length - 1][1] : "No data",
    }));
    return (
      <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
        <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>{panel.title}</div>
        <DataTable
          rows={rows}
          columns={[
            { key: "series", label: "Series" },
            { key: "value", label: "Value" },
          ]}
        />
      </div>
    );
  }

  return (
    <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
      <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>{panel.title}</div>
      <TimeSeries
        series={series.map((s) => ({
          label: Object.entries(s.labels).map(([k, v]) => `${k}=${v}`).join(", ") || q,
          points: s.points,
        }))}
      />
    </div>
  );
}

/** Single dashboard page supporting line, stat and table panels plus owner editing. */
export function DashboardPage() {
  const { id } = useParams<{ id: string }>();
  const { from, to } = useTimeRange();
  const dashes = useApi<{ dashboards?: DashboardItem[] }>("/api/dashboards");
  const me = useApi<{ user?: { username: string; role: string } }>("/api/auth/me");

  const dash = (dashes.data?.dashboards ?? []).find((d) => d.id === id) ?? null;
  const user = me.data?.user;
  const canEdit = Boolean(dash && user && (dash.owner === user.username || user.role === "admin"));

  const [editing, setEditing] = useState(false);
  const [panels, setPanels] = useState<PanelSpec[]>([]);
  const [newTitle, setNewTitle] = useState("");
  const [newQuery, setNewQuery] = useState("");
  const [newKind, setNewKind] = useState<"line" | "stat" | "table">("line");
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    if (dash) setPanels(dash.panels);
  }, [dash]);

  function movePanel(index: number, delta: -1 | 1) {
    const target = index + delta;
    if (target < 0 || target >= panels.length) return;
    const copy = [...panels];
    const [item] = copy.splice(index, 1);
    copy.splice(target, 0, item);
    setPanels(copy);
  }

  async function save() {
    if (!dash) return;
    setSaveError(null);
    const r = await apiFetch(`/api/dashboards/${dash.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: dash.title, shared: dash.shared, panels }),
    });
    if (!r.ok) {
      setSaveError(await readApiError(r));
      return;
    }
    setEditing(false);
    dashes.reload();
  }

  return (
    <ViewFrame
      title={dash?.title ?? "Dashboard"}
      loading={dashes.loading && !dash}
      error={dashes.error ?? saveError}
      actions={
        canEdit && (
          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            {editing ? "Cancel" : "Edit"}
          </button>
        )
      }
    >
      <div style={{ fontSize: 13 }}>
        <Link to="/dashboards" style={{ color: "var(--brand)" }}>
          All dashboards
        </Link>
      </div>

      {editing && (
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12, display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              New panel title
              <input value={newTitle} onChange={(e) => setNewTitle(e.target.value)} style={{ padding: "6px 8px" }} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              New panel query
              <input value={newQuery} onChange={(e) => setNewQuery(e.target.value)} style={{ padding: "6px 8px" }} />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              Kind
              <select value={newKind} onChange={(e) => setNewKind(e.target.value as "line" | "stat" | "table")} style={{ padding: "6px 8px" }}>
                <option value="line">line</option>
                <option value="stat">stat</option>
                <option value="table">table</option>
              </select>
            </label>
            <button
              type="button"
              onClick={() => {
                if (!newTitle.trim() || !newQuery.trim()) return;
                setPanels((p) => [...p, { title: newTitle.trim(), queries: [newQuery.trim()], kind: newKind, unit: "" }]);
                setNewTitle("");
                setNewQuery("");
              }}
            >
              Add panel
            </button>
          </div>
          {panels.map((p, idx) => (
            <div key={`${p.title}-${idx}`} style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13 }}>
              <span style={{ flex: 1 }}>
                {p.title} ({p.kind})
              </span>
              <button type="button" onClick={() => movePanel(idx, -1)}>Up</button>
              <button type="button" onClick={() => movePanel(idx, 1)}>Down</button>
              <button type="button" onClick={() => setPanels((prev) => prev.filter((_, i) => i !== idx))}>Remove</button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => void save()}
            style={{ alignSelf: "flex-start", padding: "6px 14px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
          >
            Save
          </button>
        </div>
      )}

      {!dash && !dashes.loading ? (
        <EmptyState message="Dashboard not found." />
      ) : panels.length === 0 ? (
        <EmptyState message="This dashboard has no panels yet." />
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
          {panels.map((p, idx) => (
            <PanelCard key={`${p.title}-${idx}`} panel={p} from={from} to={to} />
          ))}
        </div>
      )}
    </ViewFrame>
  );
}
