import { useParams, Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { TimeSeries } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { DatabasesView } from "./DatabasesView";

interface DbDetailData {
  id: string;
  name: string;
  series?: Record<string, [number, number][]>;
  tablespaces?: Array<Record<string, unknown>>;
  slow_statements?: Array<Record<string, unknown>>;
}

/** Database detail view: connections, cache hit, locks and slow statements. */
export function DatabasePage() {
  const params = useParams();
  const dbId = params["*"] ?? params.id ?? "";
  // "/databases/*" also matches plain "/databases": show the list there.
  if (!dbId) return <DatabasesView />;
  return <DatabaseDetail dbId={dbId} />;
}

function DatabaseDetail({ dbId }: { dbId: string }) {
  const { data, error } = useApi<DbDetailData>(
    dbId ? `/api/databases/${dbId}` : null
  );

  const series = data?.series ?? {};
  const connections = series.connections ?? [];
  const cacheHit = series.cache_hit_pct ?? [];
  const locksWaiting = series.locks_waiting ?? [];
  const slow = data?.slow_statements ?? [];
  const tablespaces = data?.tablespaces ?? [];

  return (
    <ViewFrame title={data?.name ?? `Database: ${dbId}`} error={error}>
      <div style={{ fontSize: 13 }}>
        <Link to="/databases" style={{ color: "var(--brand)" }}>
          All databases
        </Link>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>Connections</div>
          <TimeSeries series={[{ label: "connections", points: connections }]} />
        </div>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>Cache hit %</div>
          <TimeSeries series={[{ label: "cache_hit_pct", points: cacheHit }]} unit="%" />
        </div>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8 }}>Locks waiting / replication lag</div>
          <TimeSeries series={[{ label: "locks_waiting", points: locksWaiting }]} />
        </div>
      </div>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Slow queries</h3>
      {slow.length === 0 ? (
        <EmptyState message="No slow statements recorded." />
      ) : (
        <DataTable rows={slow} columns={Object.keys(slow[0]).map((k) => ({ key: k, label: k }))} />
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Tablespaces & backup age</h3>
      {tablespaces.length === 0 ? (
        <EmptyState message="No tablespace or backup age metrics reported." />
      ) : (
        <DataTable rows={tablespaces} columns={Object.keys(tablespaces[0]).map((k) => ({ key: k, label: k }))} />
      )}
    </ViewFrame>
  );
}
