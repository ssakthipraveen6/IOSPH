import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EmptyState } from "../../shared/EmptyState";
import { KpiStrip, KpiStripSkeleton } from "../../shared/KpiStrip";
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
  const [params, setParams] = useSearchParams();
  const statusFilter = params.get("status");
  const clusters = data?.clusters ?? [];
  const visibleClusters = statusFilter ? clusters.filter((c) => clusterHealth(c) === statusFilter) : clusters;
  const nodes = clusters.flatMap((c) => c.nodes);
  const notReady = nodes.filter((n) => !n.ready).length;
  const badPods = clusters.reduce((a, c) => a + c.unhealthy_pods.length, 0);
  const withIssues = clusters.filter((c) => clusterHealth(c) === "warning");
  // One cluster with issues: its tile opens that cluster's deep page directly.
  const issueLink = withIssues.length === 1 ? `/kubernetes/${encodeURIComponent(withIssues[0].id)}` : undefined;

  return (
    <ViewFrame title="Kubernetes" loading={loading && !data} error={error}>
      {loading && !data && <KpiStripSkeleton count={3} />}
      {clusters.length > 0 && (
        <KpiStrip
          items={[
            { label: "Clusters", value: clusters.length, sublabel: `${withIssues.length} with issues`, tone: withIssues.length ? "warn" : "ok", to: issueLink },
            { label: "Nodes ready", value: `${nodes.length - notReady} / ${nodes.length}`, sublabel: notReady ? `${notReady} not ready` : "All nodes ready", tone: notReady ? "crit" : "ok", delta: nodes.length ? `${Math.round(((nodes.length - notReady) / nodes.length) * 100)}%` : undefined, deltaGood: notReady === 0, to: issueLink },
            { label: "Pods not running", value: badPods, sublabel: "Pending, failed or crash-looping", tone: badPods ? "warn" : "ok", to: issueLink },
          ]}
        />
      )}
      {clusters.length > 0 && (
        <div className="kpi-card">
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Cluster health breakdown</div>
          <Donut
            slices={[
              { label: "Healthy", value: clusters.filter((c) => clusterHealth(c) === "healthy").length, color: "var(--ok)" },
              { label: "Warning", value: withIssues.length, color: "var(--warn)" },
              { label: "No data", value: clusters.filter((c) => clusterHealth(c) === "no_data").length, color: "var(--nodata)" },
            ]}
            onSelect={(label) => {
              const map: Record<string, string> = {
                Healthy: "healthy",
                Warning: "warning",
                "No data": "no_data",
              };
              const next = new URLSearchParams(params);
              const val = map[label];
              if (!val || statusFilter === val) next.delete("status");
              else next.set("status", val);
              setParams(next, { replace: true });
            }}
          />
        </div>
      )}
      {clusters.length === 0 && !loading ? (
        <EmptyState message="No Kubernetes clusters in the inventory. Add a k8s_cluster item to shared.yaml or to an app YAML." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={visibleClusters}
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
