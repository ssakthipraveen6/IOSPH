import { Link, useParams } from "react-router-dom";
import { CapacityBar } from "../../shared/CapacityBar";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { StatusPill } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface ClusterNode extends Record<string, unknown> {
  node: string;
  condition: string;
  ready: boolean;
}

interface ClusterNamespace extends Record<string, unknown> {
  namespace: string;
  phases: Record<string, number>;
}

interface ClusterPvc extends Record<string, unknown> {
  namespace: string;
  pvc: string;
  used_pct: number;
}

interface ClusterQuota extends Record<string, unknown> {
  namespace?: string;
  resource?: string;
  used?: string | number;
  hard?: string | number;
}

interface ClusterDetailData {
  cluster: string;
  nodes: ClusterNode[];
  namespaces: ClusterNamespace[];
  pvcs: ClusterPvc[];
  quotas: ClusterQuota[];
}

/** Cluster drill-down: nodes, namespaces, top 20 PVCs by fill and quotas. */
export function ClusterPage() {
  const { cluster } = useParams<{ cluster: string }>();
  const { data, error, loading } = useApi<ClusterDetailData>(
    cluster ? `/api/kubernetes/${encodeURIComponent(cluster)}` : null
  );

  return (
    <ViewFrame title={`Cluster: ${cluster ?? ""}`} loading={loading && !data} error={error}>
      <nav aria-label="Breadcrumb" style={{ fontSize: 13, color: "var(--muted)" }}>
        <Link to="/kubernetes" style={{ color: "var(--brand)" }}>
          Kubernetes
        </Link>{" "}
        / <span>{cluster}</span>
      </nav>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Nodes</h3>
      {!data?.nodes.length ? (
        <EmptyState message="No node status metrics reported for this cluster." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.nodes}
            columns={[
              { key: "node", label: "Node" },
              { key: "condition", label: "Condition" },
              { key: "ready", label: "State", render: (n) => <StatusPill status={n.ready ? "healthy" : "critical"} /> },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Namespaces</h3>
      {!data?.namespaces.length ? (
        <EmptyState message="No namespace pod metrics reported for this cluster." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.namespaces}
            columns={[
              {
                key: "namespace",
                label: "Namespace",
                render: (ns) => (
                  <Link
                    to={`/kubernetes/${encodeURIComponent(cluster ?? "")}/${encodeURIComponent(ns.namespace)}`}
                    style={{ color: "var(--brand)", fontWeight: 600 }}
                  >
                    {ns.namespace}
                  </Link>
                ),
              },
              {
                key: "phases",
                label: "Pods by phase",
                render: (ns) =>
                  Object.entries(ns.phases)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" · "),
              },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Top PVCs</h3>
      {!data?.pvcs.length ? (
        <EmptyState message="No PVC usage metrics reported." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.pvcs}
            columns={[
              { key: "namespace", label: "Namespace" },
              { key: "pvc", label: "PVC" },
              { key: "used_pct", label: "Used", render: (p) => <CapacityBar pct={p.used_pct} /> },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Quotas</h3>
      {!data?.quotas.length ? (
        <EmptyState message="No resource quotas reported." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={data.quotas}
            columns={[
              { key: "namespace", label: "Namespace" },
              { key: "resource", label: "Resource" },
              { key: "used", label: "Used" },
              { key: "hard", label: "Hard" },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
