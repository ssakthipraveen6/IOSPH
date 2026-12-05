import { DataTable } from "../../shared/DataTable";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";

interface JenkinsOpsData {
  controllers: Array<Record<string, unknown>>;
  queue: Array<Record<string, unknown>>;
  offline_agents: Array<Record<string, unknown>>;
  jump_servers: Array<Record<string, unknown>>;
}

export function JenkinsOps() {
  const ops = useApi<JenkinsOpsData>("/api/apps/jenkins/ops");
  const data = ops.data;

  if (ops.error && !data) {
    return (
      <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>
        Jenkins operations could not be loaded: {ops.error}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Tile
        title={`Controllers (${data?.controllers.length ?? 0}, found from the Operations Center)`}
        state={ops}
        minHeight={120}
      >
        {(d) => (
          <DataTable
            rows={d.controllers}
            columns={[
              { key: "name", label: "Controller" },
              { key: "state", label: "Status" },
              { key: "executors_busy", label: "Busy" },
              { key: "executors_total", label: "Total" },
              { key: "queue_length", label: "Queue" },
              { key: "heap_pct", label: "Heap %" },
              { key: "version", label: "Version" },
              { key: "plugin_count", label: "Plugins" },
            ]}
          />
        )}
      </Tile>
      <Tile title="Top 20 Queue Items" state={ops} minHeight={100}>
        {(d) => (
          <DataTable
            rows={d.queue}
            columns={[
              { key: "controller", label: "Controller" },
              { key: "job", label: "Job" },
              { key: "why", label: "Why" },
            ]}
          />
        )}
      </Tile>
    </div>
  );
}
