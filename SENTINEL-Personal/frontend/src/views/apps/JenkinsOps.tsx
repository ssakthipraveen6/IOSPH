import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";

interface JenkinsOpsData {
  kpis?: {
    controllers_up?: number;
    executors_busy?: number;
    build_queue?: number;
    oldest_wait_s?: number;
    success_pct?: number;
  };
  controllers?: Array<Record<string, unknown>>;
  queue?: Array<Record<string, unknown>>;
  offline_agents?: Array<Record<string, unknown>>;
  jump_servers?: Array<Record<string, unknown>>;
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

  const controllers = data?.controllers ?? [];
  const kpis = data?.kpis;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {kpis && (
        <KpiStrip
          items={[
            { label: "Controllers Up", value: kpis.controllers_up ?? controllers.length, sublabel: "Active masters", tone: "ok" },
            { label: "Executors Busy", value: kpis.executors_busy ?? 0, sublabel: "Running builds", tone: "brand" },
            {
              label: "Build Queue",
              value: kpis.build_queue ?? 0,
              sublabel: kpis.oldest_wait_s ? `oldest ${Math.round(kpis.oldest_wait_s / 60)}m` : "No wait",
              tone: (kpis.build_queue ?? 0) > 10 ? "crit" : "ok",
            },
            { label: "Success 24h", value: kpis.success_pct !== undefined ? `${kpis.success_pct}%` : "—", sublabel: "Pipeline pass rate", tone: (kpis.success_pct ?? 100) >= 90 ? "ok" : "warn" },
          ]}
        />
      )}
      <Tile
        title={`Controllers (${controllers.length}, found from the Operations Center)`}
        state={ops}
        minHeight={120}
      >
        {(d) => (
          <DataTable
            rows={d.controllers ?? []}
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
            rows={d.queue ?? []}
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
