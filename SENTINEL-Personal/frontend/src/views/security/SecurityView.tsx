import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatTile } from "../../shared/StatTile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface SecurityAppRow {
  app: string;
  critical: number;
  high: number;
  total: number;
}

interface SecurityData {
  tiles: { hosts_scanned: number; critical: number; high: number; eol_components: number };
  db_age_days?: number | null;
  db_stale_warning: string | null;
  by_app?: SecurityAppRow[];
  eol?: Array<{ app: string; component?: string; version?: string; eol_date?: string }>;
  findings: Array<Record<string, unknown>>;
}

interface ComplianceRow extends Record<string, unknown> {
  app: string;
  critical: number;
  high: number;
  total: number;
  posture: string;
}

export function SecurityView() {
  const { data, error, loading } = useApi<SecurityData>("/api/security");
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "posture" ? "posture" : "findings";

  const tileKeys: Array<[keyof SecurityData["tiles"], string]> = [
    ["hosts_scanned", "Hosts scanned"],
    ["critical", "Critical"],
    ["high", "High"],
    ["eol_components", "EOL components"],
  ];

  const crit = data?.tiles?.critical ?? 0;
  const high = data?.tiles?.high ?? 0;
  const hostsScanned = data?.tiles?.hosts_scanned ?? 0;
  const eolCount = data?.tiles?.eol_components ?? data?.eol?.length ?? 0;
  const byApp = data?.by_app ?? [];
  const totalOpen = byApp.reduce((acc, row) => acc + row.total, 0);
  const postureRows: ComplianceRow[] = byApp.map((row) => ({
    app: row.app,
    critical: row.critical,
    high: row.high,
    total: row.total,
    posture: row.critical > 0 ? "Non-compliant" : row.high > 0 ? "Review" : "Compliant",
  }));

  function setTab(next: "findings" | "posture") {
    const updated = new URLSearchParams(params);
    if (next === "findings") updated.delete("tab");
    else updated.set("tab", next);
    setParams(updated, { replace: true });
  }

  return (
    <ViewFrame title="Security & EOL" loading={loading && !data} error={error}>
      {data?.db_stale_warning && (
        <div style={{ padding: 10, borderRadius: 6, border: "1px solid var(--warn)", color: "var(--warn)", fontSize: 13 }}>
          {data.db_stale_warning}
        </div>
      )}

      <div role="tablist" aria-label="Security tabs" style={{ display: "flex", gap: 6 }}>
        {(
          [
            { id: "findings", label: "Findings" },
            { id: "posture", label: "Per-app posture" },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            style={{
              padding: "6px 14px",
              borderRadius: 6,
              border: "1px solid var(--line)",
              background: tab === t.id ? "var(--brand)" : "var(--panel)",
              color: tab === t.id ? "var(--brand-ink)" : "var(--text)",
              fontWeight: tab === t.id ? 700 : 500,
              cursor: "pointer",
              fontSize: 13,
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "findings" ? (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
            {tileKeys.map(([k, label]) => (
              <StatTile key={k} label={label} value={data?.tiles?.[k] ?? null} loading={loading && !data} />
            ))}
          </div>
          <DataTable
            rows={data?.findings ?? []}
            loading={loading}
            columns={[
              { key: "severity", label: "Severity" },
              { key: "cve", label: "CVE" },
              { key: "app", label: "App" },
              { key: "host", label: "Host" },
              { key: "package", label: "Package" },
              { key: "installed", label: "Installed" },
              { key: "fixed", label: "Fixed" },
            ]}
          />
        </>
      ) : (
        <>
          {data && (
            <KpiStrip
              items={[
                { label: "Critical CVEs", value: crit, sublabel: "Immediate patch required", tone: crit > 0 ? "crit" : "ok" },
                { label: "High CVEs", value: high, sublabel: "Scheduled remediation", tone: high > 0 ? "warn" : "ok" },
                { label: "Hosts scanned", value: hostsScanned, sublabel: data.db_age_days != null ? `DB age: ${data.db_age_days}d` : "Scanner active", tone: "brand", to: "/hosts" },
                { label: "EOL software hits", value: eolCount, sublabel: "End-of-life runtimes", tone: eolCount > 0 ? "warn" : "ok", to: "/versions" },
              ]}
            />
          )}
          {data && (
            <div className="kpi-card">
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Open findings severity split</div>
              <Donut
                slices={[
                  { label: "Critical", value: crit, color: "var(--crit)" },
                  { label: "High", value: high, color: "var(--warn)" },
                  { label: "Other / Medium", value: Math.max(0, totalOpen - crit - high), color: "var(--nodata)" },
                ]}
              />
            </div>
          )}
          <DataTable
            rows={postureRows}
            loading={loading}
            columns={[
              {
                key: "app",
                label: "Application",
                render: (r) => (
                  <Link to={`/apps/${r.app}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                    {r.app}
                  </Link>
                ),
              },
              { key: "critical", label: "Critical CVEs" },
              { key: "high", label: "High CVEs" },
              { key: "total", label: "Total open" },
              { key: "posture", label: "Posture" },
            ]}
          />
        </>
      )}
    </ViewFrame>
  );
}
