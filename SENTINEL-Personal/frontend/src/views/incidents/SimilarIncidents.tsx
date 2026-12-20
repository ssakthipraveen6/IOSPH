import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { useApi } from "../../shared/useApi";
import { labelFor } from "../../shared/labels";

interface SimilarItem {
  id: string;
  root: string;
  layer: string;
  started_at: string;
  likely_change: string | null;
  verdict: string | null;
  score: number;
  why: string;
}

/** Past closed incidents most like the selected one, with why each one matched. */
export function SimilarIncidents({ problemId, onOpen }: { problemId: string; onOpen: (id: string) => void }) {
  const { data, error, loading } = useApi<{ items?: SimilarItem[] }>(`/api/problems/${encodeURIComponent(problemId)}/similar`);
  const items = data?.items ?? [];
  return (
    <section aria-label="Similar past incidents" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Similar past incidents</h3>
      {error && <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{error}</div>}
      {!loading && !error && items.length === 0 && <EmptyState message="No similar past incidents found." />}
      {items.map((i) => (
        <div
          key={i.id}
          style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 10, fontSize: 13 }}
        >
          <button
            type="button"
            onClick={() => onOpen(i.id)}
            style={{ background: "none", border: 0, padding: 0, color: "var(--brand)", fontWeight: 600, cursor: "pointer" }}
          >
            {i.id}
          </button>{" "}
          on <EntityLink kind="component" id={i.root} /> ({i.layer}), {i.started_at.slice(0, 10)}. Match {Math.round(i.score * 100)}%:{" "}
          {i.why || "similar pattern"}.
          {i.likely_change && <> Likely change: {i.likely_change}.</>}
          {i.verdict && <> Verdict: {labelFor("verdict", i.verdict)}.</>}
        </div>
      ))}
    </section>
  );
}
