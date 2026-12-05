import { DataTable } from "../../shared/DataTable";
import { StatTile } from "../../shared/StatTile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface SecurityData {
  tiles: { hosts_scanned: number; critical: number; high: number; eol_components: number };
  db_stale_warning: string | null;
  findings: Array<Record<string, unknown>>;
}

export function SecurityView() {
  const { data, error, loading } = useApi<SecurityData>("/api/security");
  const tileKeys: Array<[keyof SecurityData["tiles"], string]> = [
    ["hosts_scanned", "Hosts scanned"],
    ["critical", "Critical"],
    ["high", "High"],
    ["eol_components", "EOL components"],
  ];

  return (
    <ViewFrame title="Security & EOL" loading={loading && !data} error={error}>
      {data?.db_stale_warning && (
        <div style={{ padding: 10, borderRadius: 6, border: "1px solid var(--warn)", color: "var(--warn)", fontSize: 13 }}>
          {data.db_stale_warning}
        </div>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
        {tileKeys.map(([k, label]) => (
          <StatTile key={k} label={label} value={data?.tiles?.[k] ?? null} loading={loading && !data} />
        ))}
      </div>
      <DataTable
        rows={data?.findings ?? []}
        loading={loading}
        columns={[
          { key: "severity", label: "Severity" },
          { key: "cve", label: "CVE" },
          { key: "app", label: "App" },
          { key: "host", label: "Host" },
          { key: "package", label: "Package" },
          { key: "installed", label: "Installed" },
          { key: "fixed", label: "Fixed" },
        ]}
      />
    </ViewFrame>
  );
}
