import { useSearchParams } from "react-router-dom";
import { CapacityBar } from "../../shared/CapacityBar";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip, KpiStripSkeleton } from "../../shared/KpiStrip";
import { StatusPill } from "../../shared/StatusPill";
import { upToStatus } from "../../shared/status";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface NasShareRow extends Record<string, unknown> {
  id: string;
  app: string;
  name: string;
  up: boolean | null;
  used_pct: number | null;
  latency_ms: number | null;
  days_until_full: number | null;
}

/** NAS shares table with capacity bar, days until full and probe write latency. */
export function StorageView() {
  const { data, error, loading, degraded } = useApi<{ nas_shares?: NasShareRow[] }>("/api/avi-nas");
  const [params, setParams] = useSearchParams();
  const statusFilter = params.get("status");
  const exportFilter = params.get("export")?.toLowerCase() ?? "";
  const rows = data?.nas_shares ?? [];
  const visibleRows = rows
    .filter((r) => {
      if (!statusFilter) return true;
      if (statusFilter === "down") return r.up === false;
      if (statusFilter === "near_full") return (r.used_pct ?? 0) >= 85;
      return r.up !== false && (r.used_pct ?? 0) < 85;
    })
    .filter((r) => !exportFilter || r.name.toLowerCase().includes(exportFilter) || r.id.toLowerCase().includes(exportFilter));
  const down = rows.filter((r) => r.up === false).length;
  const full = rows.filter((r) => (r.used_pct ?? 0) >= 85).length;
  const soon = rows.filter((r) => r.days_until_full !== null && r.days_until_full <= 30);
  const lat = rows.map((r) => r.latency_ms).filter((v): v is number => v !== null);
  // The share that fills first opens its app's deep page.
  const firstFull = [...soon].sort((a, b) => (a.days_until_full ?? 0) - (b.days_until_full ?? 0))[0];

  return (
    <ViewFrame
      title="Storage (NAS)"
      loading={loading && !data}
      error={error}
      degraded={degraded}
      degradedWhat="metrics store"
    >
      {loading && !data && <KpiStripSkeleton count={4} />}
      {rows.length > 0 && (
        <KpiStrip
          items={[
            { label: "NAS shares", value: rows.length, sublabel: `${rows.length - down} reachable`, tone: down ? "crit" : "ok", delta: `${Math.round(((rows.length - down) / rows.length) * 100)}% up`, deltaGood: down === 0 },
            { label: "Above 85% used", value: full, sublabel: "Clean up or extend", tone: full ? "warn" : "ok" },
            {
              label: "Full within 30 days",
              value: soon.length,
              sublabel: firstFull ? `${firstFull.name}: ${firstFull.days_until_full} days` : "At current growth",
              tone: soon.length ? "warn" : "ok",
              to: firstFull ? `/apps/${firstFull.app}` : undefined,
            },
            { label: "Write latency", value: lat.length ? `${Math.max(...lat)} ms` : "—", sublabel: "Slowest share (probe write)", tone: "brand", trend: lat.length > 1 ? lat : undefined },
          ]}
        />
      )}
      {rows.length > 0 && (
        <div className="kpi-card">
          <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>Capacity distribution</div>
          <Donut
            slices={[
              { label: "Healthy (<85%)", value: rows.filter((r) => r.up !== false && (r.used_pct ?? 0) < 85).length, color: "var(--ok)" },
              { label: "Near full (>=85%)", value: full, color: "var(--warn)" },
              { label: "Down", value: down, color: "var(--crit)" },
            ]}
            onSelect={(label) => {
              const map: Record<string, string> = {
                "Healthy (<85%)": "healthy",
                "Near full (>=85%)": "near_full",
                Down: "down",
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
      {rows.length === 0 && !loading ? (
        <EmptyState message="No NAS shares in the inventory. Add a nas_share component to an app YAML." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={visibleRows}
            columns={[
              { key: "app", label: "App", render: (r) => <EntityLink kind="app" id={r.app} /> },
              { key: "name", label: "Share" },
              { key: "up", label: "State", render: (r) => <StatusPill status={upToStatus(r.up)} /> },
              {
                key: "used_pct",
                label: "Used",
                render: (r) => (r.used_pct !== null ? <CapacityBar pct={r.used_pct} /> : "No data"),
              },
              {
                key: "days_until_full",
                label: "Days until full",
                render: (r) => (r.days_until_full !== null ? String(r.days_until_full) : "—"),
              },
              {
                key: "latency_ms",
                label: "Latency",
                render: (r) => (r.latency_ms !== null ? `${r.latency_ms} ms` : "No data"),
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
