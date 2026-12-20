import { DataTable, type Column } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { useApi } from "../../shared/useApi";
import { Skeleton } from "../../shared/Skeleton";

interface NetworkPathItem extends Record<string, unknown> {
  id: string;
  src: string;
  dst: string;
  host: string;
  port: number | null;
  protocol: string;
  source: string;
  expect: string;
  checks: string[];
}

interface NetworkPathsPayload {
  app: string;
  paths: NetworkPathItem[];
}

export function NetworkPathsTab({ appId }: { appId: string }) {
  const api = useApi<NetworkPathsPayload>(`/api/apps/${encodeURIComponent(appId)}/network-paths`);
  const rows = api.data?.paths ?? [];

  const cols: Column<NetworkPathItem>[] = [
    { key: "src", label: "From", render: (r) => r.src },
    { key: "dst", label: "To", render: (r) => r.dst },
    {
      key: "endpoint",
      label: "Host:Port",
      render: (r) => (r.port ? `${r.host}:${r.port}` : r.host),
    },
    { key: "protocol", label: "Protocol", render: (r) => r.protocol },
    {
      key: "expect",
      label: "Expect",
      render: (r) => (
        <span style={{ fontWeight: 600, color: r.expect === "blocked" ? "var(--warn)" : "var(--ok)" }}>
          {r.expect}
        </span>
      ),
    },
    { key: "checks", label: "Checks", render: (r) => r.checks.join(", ") },
    { key: "source", label: "Source", render: (r) => r.source },
  ];

  if (api.loading && !api.data) {
    return <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={60} radius={8} /></div>;
  }
  if (api.error) {
    return <div style={{ color: "var(--crit)", fontSize: 13 }}>{api.error}</div>;
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
        Auto-derived connectivity matrix from inventory ({rows.length} paths). Add overrides or{" "}
        <code>expect: blocked</code> rules in <code>inventory/connectivity.yaml</code>.
      </div>
      {rows.length === 0 ? (
        <EmptyState message="No network paths derived for this application." />
      ) : (
        <DataTable rows={rows} columns={cols} />
      )}
    </div>
  );
}
