import { DataTable } from "./DataTable";
import { useApi } from "./useApi";

interface ChangeRow extends Record<string, unknown> {
  at: string;
  source: string;
  component: string | null;
  host: string | null;
  summary: string;
}

/** Past and upcoming changes (ServiceNow and host changes) for one app or one host. */
export function ScopedChanges({ app, host }: { app?: string; host?: string }) {
  const params = new URLSearchParams();
  if (app) params.set("app", app);
  if (host) params.set("host", host);
  const { data, error, loading } = useApi<{ timeline?: ChangeRow[] }>(`/api/changes?${params.toString()}`);
  const rows = data?.timeline ?? [];

  if (error && !data) return <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>Changes could not be loaded: {error}</div>;
  if (!loading && rows.length === 0) return <div style={{ color: "var(--muted)", fontSize: 13 }}>No recorded changes.</div>;
  return (
    <DataTable
      rows={rows}
      loading={loading}
      defaultSort={{ key: "at", dir: "desc" }}
      columns={[
        { key: "at", label: "Time" },
        { key: "source", label: "Source" },
        { key: "component", label: "Component" },
        { key: "host", label: "Host" },
        { key: "summary", label: "Summary" },
      ]}
    />
  );
}
