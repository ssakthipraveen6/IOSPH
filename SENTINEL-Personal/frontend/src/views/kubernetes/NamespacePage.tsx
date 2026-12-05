import { Link, useParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { StatusPill } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface WorkloadRow extends Record<string, unknown> {
  name: string;
  desired: number;
  ready: number;
}

interface PodRow extends Record<string, unknown> {
  pod: string;
  workload: string;
  phase: string;
  node: string;
}

interface NamespaceDetailData {
  cluster: string;
  namespace: string;
  workloads: WorkloadRow[];
  pods: PodRow[];
}

/** Namespace drill-down: workloads and pods. */
export function NamespacePage() {
  const { cluster, ns } = useParams<{ cluster: string; ns: string }>();
  const { data, error, loading } = useApi<NamespaceDetailData>(
    cluster && ns
      ? `/api/kubernetes/${encodeURIComponent(cluster)}/namespaces/${encodeURIComponent(ns)}`
      : null
  );

  return (
    <ViewFrame title={`Namespace: ${ns ?? ""}`} loading={loading && !data} error={error}>
      <nav aria-label="Breadcrumb" style={{ fontSize: 13, color: "var(--muted)" }}>
        <Link to="/kubernetes" style={{ color: "var(--brand)" }}>
          Kubernetes
        </Link>{" "}
        /{" "}
        <Link to={`/kubernetes/${encodeURIComponent(cluster ?? "")}`} style={{ color: "var(--brand)" }}>
          {cluster}
        </Link>{" "}
        / <span>{ns}</span>
      </nav>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Workloads</h3>
      {!data?.workloads.length ? (
        <EmptyState message="No workloads found in this namespace." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.workloads}
            columns={[
              {
                key: "name",
                label: "Workload",
                render: (w) => (
                  <Link
                    to={`/kubernetes/${encodeURIComponent(cluster ?? "")}/${encodeURIComponent(ns ?? "")}/${encodeURIComponent(w.name)}`}
                    style={{ color: "var(--brand)", fontWeight: 600 }}
                  >
                    {w.name}
                  </Link>
                ),
              },
              { key: "ready", label: "Ready / Desired", render: (w) => `${w.ready} / ${w.desired}` },
              {
                key: "desired",
                label: "State",
                render: (w) => <StatusPill status={w.ready >= w.desired ? "healthy" : "warning"} />,
              },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Pods</h3>
      {!data?.pods.length ? (
        <EmptyState message="No pods found in this namespace." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.pods}
            columns={[
              { key: "pod", label: "Pod" },
              { key: "workload", label: "Workload" },
              {
                key: "phase",
                label: "Phase",
                render: (p) => <StatusPill status={p.phase === "Running" ? "healthy" : "warning"} />,
              },
              { key: "node", label: "Node" },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
