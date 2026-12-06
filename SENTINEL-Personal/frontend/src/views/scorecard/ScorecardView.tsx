import { Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { delta } from "../../shared/delta";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface ScorecardRow extends Record<string, unknown> {
  app: string;
  name: string;
  status: HealthStatus;
  availability_pct: number;
  p95_journey_ms: number | null;
  p95_prev_ms: number | null;
  change_points: number;
  open_cves: number;
  dominant_cause_layer: string;
}

interface ScorecardPayload {
  unavailable?: boolean;
  products: ScorecardRow[];
}

/** Per-product SRE scorecard with linked availability, journey latency, changes, CVEs, and cause layer. */
export function ScorecardView() {
  const { data, error, loading, degraded } = useApi<ScorecardPayload>("/api/scorecard");
  const rows = data?.products ?? [];
  const avgAvail = rows.length
    ? (rows.reduce((acc, r) => acc + r.availability_pct, 0) / rows.length).toFixed(1)
    : "—";
  const totalCves = rows.reduce((acc, r) => acc + r.open_cves, 0);
  const totalChanges = rows.reduce((acc, r) => acc + r.change_points, 0);
  const degradedApps = rows.filter((r) => r.status === "critical" || r.status === "warning").length;

  return (
    <ViewFrame
      title="Product Scorecard"
      loading={loading && !data}
      error={error}
      degraded={degraded || data?.unavailable}
      degradedWhat="metrics store"
    >
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "Products", value: rows.length, sublabel: `${degradedApps} degraded`, tone: degradedApps ? "warn" : "ok", to: "/apps" },
            { label: "Healthy components", value: `${avgAvail}%`, sublabel: "Component rollup", tone: Number(avgAvail) >= 99 ? "ok" : "warn", to: "/slos" },
            { label: "Change points (7d)", value: totalChanges, sublabel: "Host + ITSM changes", tone: "brand", to: "/changes" },
            { label: "Open CVEs", value: totalCves, sublabel: "Unpatched findings", tone: totalCves > 0 ? "crit" : "ok", to: "/security" },
          ]}
        />
      )}

      <DataTable
        rows={rows}
        loading={loading}
        columns={[
          {
            key: "name",
            label: "Product",
            render: (r) => (
              <Link to={`/apps/${r.app}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                {r.name}
              </Link>
            ),
          },
          { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} /> },
          {
            key: "availability_pct",
            label: "Healthy components %",
            render: (r) => (
              <Link to="/slos" style={{ color: "var(--brand)", fontWeight: 600 }}>
                {r.availability_pct}%
              </Link>
            ),
          },
          {
            key: "p95_journey_ms",
            label: "P95 journey latency",
            render: (r) => {
              if (r.p95_journey_ms === null) {
                return (
                  <Link to={`/apps/${r.app}`} style={{ color: "var(--muted)" }}>
                    —
                  </Link>
                );
              }
              const d =
                r.p95_prev_ms !== null
                  ? delta(r.p95_journey_ms, r.p95_prev_ms, { higherIsBetter: false })
                  : null;
              return (
                <Link to={`/apps/${r.app}`} style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                  <span style={{ fontWeight: 600 }}>{r.p95_journey_ms} ms</span>
                  {d && d.pct !== null && (
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        color: d.good === true ? "var(--ok)" : d.good === false ? "var(--crit)" : "var(--muted)",
                      }}
                    >
                      ({d.text})
                    </span>
                  )}
                </Link>
              );
            },
          },
          {
            key: "change_points",
            label: "Change points",
            render: (r) => (
              <Link to="/changes" style={{ color: r.change_points > 0 ? "var(--warn)" : "var(--text)", fontWeight: 600 }}>
                {r.change_points}
              </Link>
            ),
          },
          {
            key: "open_cves",
            label: "Open CVEs",
            render: (r) => (
              <Link to="/security" style={{ color: r.open_cves > 0 ? "var(--crit)" : "var(--ok)", fontWeight: 600 }}>
                {r.open_cves}
              </Link>
            ),
          },
          {
            key: "dominant_cause_layer",
            label: "Dominant cause layer",
            render: (r) => (
              <Link to="/correlation" style={{ color: r.dominant_cause_layer === "none" ? "var(--muted)" : "var(--brand)", fontWeight: 600 }}>
                {r.dominant_cause_layer}
              </Link>
            ),
          },
        ]}
      />
    </ViewFrame>
  );
}
