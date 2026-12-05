import { useState } from "react";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { inputStyle } from "../../shared/styles";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface HostRow extends Record<string, unknown> {
  host: string;
  app: string | null;
  os: string | null;
  site: string;
  status: HealthStatus;
  cpu_pct: number | null;
  mem_pct: number | null;
  worst_disk_pct: number | null;
  agent_version: string | null;
  not_in_inventory: boolean;
}

export function HostsList() {
  const { data, error, loading } = useApi<{ hosts?: HostRow[] }>("/api/hosts");
  const [filter, setFilter] = useState("");
  const rows = data?.hosts ?? [];

  const filtered = rows.filter((r) => r.host.toLowerCase().includes(filter.toLowerCase()));

  return (
    <ViewFrame
      title="Hosts"
      loading={loading && !data}
      error={error}
      actions={
        <input
          type="search"
          placeholder="Filter hosts…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={inputStyle}
        />
      }
    >
      <DataTable
        rows={filtered}
        loading={loading}
        pageSize={100}
        columns={[
          { key: "host", label: "Host", render: (r) => <EntityLink kind="host" id={r.host} /> },
          { key: "app", label: "App", render: (r) => (r.app ? <EntityLink kind="app" id={r.app} /> : "Not in inventory") },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
          { key: "site", label: "Site" },
        ]}
      />
    </ViewFrame>
  );
}
