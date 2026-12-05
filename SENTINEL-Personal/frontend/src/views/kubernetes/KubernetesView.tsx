import { Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface ClusterSummary extends Record<string, unknown> {
  id: string;
  name: string;
  nodes: Array<{ node: string; condition: string; ready: boolean }>;
  unhealthy_pods: Array<{ pod: string; namespace: string; phase: string }>;
}

function clusterHealth(c: ClusterSummary): HealthStatus {
  if (c.nodes.length === 0 && c.unhealthy_pods.length === 0) return "no_data";
  if (c.nodes.some((n) => !n.ready) || c.unhealthy_pods.length > 0) return "warning";
  return "healthy";
}

/** List of Kubernetes clusters with node readiness and unhealthy pod counts. */
export function KubernetesView() {
  const { data, error, loading } = useApi<{ clusters?: ClusterSummary[] }>("/api/kubernetes");
  const clusters = data?.clusters ?? [];

  return (
    <ViewFrame title="Kubernetes" loading={loading && !data} error={error}>
      {clusters.length === 0 && !loading ? (
        <EmptyState message="No Kubernetes clusters in the inventory. Add a k8s_cluster item to shared.yaml or to an app YAML." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={clusters}
            columns={[
              {
                key: "name",
                label: "Cluster",
                render: (c) => (
                  <Link to={`/kubernetes/${encodeURIComponent(c.id)}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                    {c.name}
                  </Link>
                ),
              },
              { key: "id", label: "State", render: (c) => <StatusPill status={clusterHealth(c)} /> },
              {
                key: "nodes",
                label: "Nodes ready",
                render: (c) => `${c.nodes.filter((n) => n.ready).length} / ${c.nodes.length}`,
              },
              {
                key: "unhealthy_pods",
                label: "Pods not running",
                render: (c) => String(c.unhealthy_pods.length),
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
