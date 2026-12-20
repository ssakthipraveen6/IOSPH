import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { StatTile } from "../../shared/StatTile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface FleetHost extends Record<string, unknown> {
  host: string;
  app: string | null;
  os: string | null;
  region: string | null;
  state: string;
  last_seen: string | null;
  agent_version: string | null;
  probe_version: string | null;
  version_drift: boolean;
  config_drift: boolean;
}

interface FleetData {
  totals: {
    total: number;
    by_state: Record<string, number>;
  };
  versions: Record<string, number>;
  hosts: FleetHost[];
}

export function CollectorsView() {
  // ?state=silent comes from the Home "Agents online" tile.
  const [searchParams] = useSearchParams();
  const [stateFilter, setStateFilter] = useState(() => searchParams.get("state") ?? "");
  const [appFilter, setAppFilter] = useState("");
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  async function runCollectorAction(endpoint: string, label: string) {
    setActionMsg(null);
    const r = await apiFetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
    const d = await r.json().catch(() => ({}));
    setActionMsg(r.ok ? `${label}: ${d.status ?? "OK"}` : `${label} failed: ${d.detail ?? r.status}`);
  }

  const params = new URLSearchParams();
  if (stateFilter) params.set("state", stateFilter);
  if (appFilter) params.set("app", appFilter);
  const { data: fleet, error, loading } = useApi<FleetData>(`/api/fleet?${params.toString()}`, {
    keepPreviousData: true,
  });

  const statStates = ["reporting", "silent", "never_reported", "unknown_host"];

  return (
    <ViewFrame
      title="Collectors & agents"
      loading={loading && !fleet}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            onClick={() => void runCollectorAction("/api/collectors/config/validate", "Validate")}
            style={{ padding: "5px 10px", borderRadius: 6, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
          >
            Validate config
          </button>
          <button
            type="button"
            onClick={() => void runCollectorAction("/api/collectors/rollout", "Rollout")}
            style={{ padding: "5px 10px", borderRadius: 6, border: "none", background: "var(--brand)", color: "var(--brand-ink)", cursor: "pointer", fontSize: 12, fontWeight: 600 }}
          >
            Roll out config
          </button>
        </div>
      }
    >
      {actionMsg && <div style={{ fontSize: 12, color: "var(--muted)" }}>{actionMsg}</div>}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
        {(fleet ? Object.entries(fleet.totals.by_state) : statStates.map((s) => [s, null] as const)).map(([st, cnt]) => (
          <StatTile key={st} label={st.replace("_", " ")} value={cnt} loading={loading && !fleet} />
        ))}
      </div>

      <div style={{ display: "flex", gap: 8 }}>
        <select
          aria-label="Filter by state"
          value={stateFilter}
          onChange={(e) => setStateFilter(e.target.value)}
          style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
        >
          <option value="">All states</option>
          <option value="reporting">Reporting</option>
          <option value="silent">Silent</option>
          <option value="never_reported">Never reported</option>
          <option value="unknown_host">Unknown host</option>
        </select>
        <input
          type="text"
          placeholder="Filter by app..."
          value={appFilter}
          onChange={(e) => setAppFilter(e.target.value)}
          style={{ padding: "4px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
        />
      </div>

      <DataTable
        rows={fleet?.hosts ?? []}
        loading={loading}
        columns={[
          { key: "host", label: "Host" },
          { key: "app", label: "App" },
          { key: "os", label: "OS" },
          { key: "state", label: "State" },
          { key: "agent_version", label: "Agent version" },
          { key: "probe_version", label: "Probe version" },
        ]}
      />
    </ViewFrame>
  );
}
