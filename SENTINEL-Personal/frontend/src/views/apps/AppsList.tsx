import { useState } from "react";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { inputStyle } from "../../shared/styles";
import { countsText, type AppCount } from "../../shared/appCounts";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface AppRow extends Record<string, unknown> {
  app: string;
  name: string;
  owner_group: string;
  status: HealthStatus;
  components: number;
  counts?: AppCount[];
}

export function AppsList() {
  const { data, error, loading } = useApi<{ apps?: AppRow[] }>("/api/apps");
  const [filter, setFilter] = useState("");
  const rows = data?.apps ?? [];

  const filtered = rows.filter(
    (r) =>
      r.app.toLowerCase().includes(filter.toLowerCase()) ||
      r.name.toLowerCase().includes(filter.toLowerCase())
  );

  return (
    <ViewFrame
      title="Applications"
      loading={loading && !data}
      error={error}
      actions={
        <input
          type="search"
          placeholder="Filter apps…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          style={inputStyle}
        />
      }
    >
      <DataTable
        rows={filtered}
        loading={loading}
        columns={[
          { key: "name", label: "App", render: (r) => <EntityLink kind="app" id={r.app} label={r.name} /> },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
          { key: "owner_group", label: "Owner" },
          { key: "components", label: "Components" },
          { key: "counts", label: "Size", render: (r) => countsText(r.counts) || "—" },
        ]}
      />
    </ViewFrame>
  );
}
