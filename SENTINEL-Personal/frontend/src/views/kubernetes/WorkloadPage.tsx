import { Link, useParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { ScopedLogs } from "../../shared/ScopedLogs";
import { StatusPill } from "../../shared/StatusPill";
import { TimeSeries } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface WorkloadPod extends Record<string, unknown> {
  pod: string;
  phase: string;
  restarts: number;
}

interface WarningEvent extends Record<string, unknown> {
  at: string;
  reason: string;
  message: string;
}

interface WorkloadDetailData {
  cluster: string;
  namespace: string;
  workload: string;
  pods: WorkloadPod[];
  warning_events: WarningEvent[];
}

interface MetricQueryResp {
  results?: Array<{
    query: string;
    series: Array<{ labels: Record<string, string>; points: [number, number][] }>;
  }>;
}

function toLines(
  resp: MetricQueryResp | null,
  fallbackLabel: string
): Array<{ label: string; points: [number, number][] }> {
  const first = resp?.results?.[0];
  if (!first) return [];
  return first.series.map((s) => ({
    label: s.labels.pod || fallbackLabel,
    points: s.points,
  }));
}

/** Workload drill-down: pods, warning events, CPU/memory charts and scoped logs. */
export function WorkloadPage() {
  const { cluster, ns, workload } = useParams<{ cluster: string; ns: string; workload: string }>();
  const { data, error, loading } = useApi<WorkloadDetailData>(
    cluster && ns && workload
      ? `/api/kubernetes/${encodeURIComponent(cluster)}/namespaces/${encodeURIComponent(ns)}/workloads/${encodeURIComponent(workload)}`
      : null
  );
  const cpu = useApi<MetricQueryResp>(
    ns ? `/api/metrics/query?q=${encodeURIComponent(`container_cpu_usage_seconds_total{namespace="${ns}"}`)}` : null
  );
  const mem = useApi<MetricQueryResp>(
    ns ? `/api/metrics/query?q=${encodeURIComponent(`container_memory_working_set_bytes{namespace="${ns}"}`)}` : null
  );

  const cpuLines = toLines(cpu.data, "CPU");
  const memLines = toLines(mem.data, "Memory");

  return (
    <ViewFrame title={`Workload: ${workload ?? ""}`} loading={loading && !data} error={error}>
      <nav aria-label="Breadcrumb" style={{ fontSize: 13, color: "var(--muted)" }}>
        <Link to="/kubernetes" style={{ color: "var(--brand)" }}>
          Kubernetes
        </Link>{" "}
        /{" "}
        <Link to={`/kubernetes/${encodeURIComponent(cluster ?? "")}`} style={{ color: "var(--brand)" }}>
          {cluster}
        </Link>{" "}
        /{" "}
        <Link
          to={`/kubernetes/${encodeURIComponent(cluster ?? "")}/${encodeURIComponent(ns ?? "")}`}
          style={{ color: "var(--brand)" }}
        >
          {ns}
        </Link>{" "}
        / <span>{workload}</span>
      </nav>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Pods</h3>
      {!data?.pods.length ? (
        <EmptyState message="No pods found for this workload." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.pods}
            columns={[
              { key: "pod", label: "Pod" },
              {
                key: "phase",
                label: "Phase",
                render: (p) => <StatusPill status={p.phase === "Running" ? "healthy" : "warning"} />,
              },
              { key: "restarts", label: "Restarts" },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Recent events</h3>
      {!data?.warning_events.length ? (
        <EmptyState message="No warning events recorded in the last hour." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.warning_events}
            columns={[
              { key: "at", label: "Time" },
              { key: "reason", label: "Reason" },
              { key: "message", label: "Message" },
            ]}
          />
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>CPU</div>
          <TimeSeries series={cpuLines} />
        </div>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>Memory</div>
          <TimeSeries series={memLines} />
        </div>
      </div>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Logs</h3>
      <ScopedLogs app={ns} />
    </ViewFrame>
  );
}
