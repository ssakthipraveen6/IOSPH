import { useState } from "react";
import { apiFetch } from "../../api/client";
import { AiPanel } from "../../shared/AiPanel";
import { EmptyState } from "../../shared/EmptyState";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { Topology } from "../home/Topology";

interface ImpactProblem {
  id: string;
  root: string;
  affected_apps: string[];
  at_risk_apps: string[];
}

/** Impact map rendering live topology, problem root/at-risk highlights, verdicts and AI explanations. */
export function ImpactView() {
  const { data, error, loading, reload } = useApi<{ problems?: ImpactProblem[] }>("/api/problems");
  const [verdictError, setVerdictError] = useState<string | null>(null);

  async function verdict(id: string, v: "confirmed" | "rejected") {
    setVerdictError(null);
    const r = await apiFetch(`/api/problems/${id}/verdict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verdict: v }),
    });
    if (!r.ok) {
      setVerdictError(await readApiError(r));
      return;
    }
    reload();
  }

  const problems = data?.problems ?? [];
  const roots = Array.from(new Set(problems.map((p) => p.root)));
  const atRisk = Array.from(new Set(problems.flatMap((p) => p.at_risk_apps)));

  return (
    <ViewFrame title="Impact" error={error ?? verdictError}>
      {(roots.length > 0 || atRisk.length > 0) && (
        <div
          role="status"
          style={{
            background: "var(--panel)",
            border: "1px solid var(--warn)",
            borderRadius: 8,
            padding: 10,
            fontSize: 13,
          }}
        >
          {roots.length > 0 && (
            <div>
              <strong>Problem roots:</strong> {roots.join(", ")}
            </div>
          )}
          {atRisk.length > 0 && (
            <div>
              <strong>At-risk apps:</strong> {atRisk.join(", ")}
            </div>
          )}
        </div>
      )}

      <Topology />

      {problems.length === 0 && !loading ? (
        <EmptyState message="No open problems impacting the estate." />
      ) : (
        problems.map((p) => (
          <div
            key={p.id}
            style={{
              background: "var(--panel)",
              border: "1px solid var(--line)",
              borderRadius: 8,
              padding: 12,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div>
              <strong>Root:</strong> {p.root}
            </div>
            <div style={{ fontSize: 13, color: "var(--muted)" }}>
              Affected: {p.affected_apps.join(", ")} | At risk: {p.at_risk_apps.join(", ")}
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" onClick={() => void verdict(p.id, "confirmed")}>
                Confirm
              </button>
              <button type="button" onClick={() => void verdict(p.id, "rejected")}>
                Reject
              </button>
            </div>
            <AiPanel kind="problem" id={p.id} />
          </div>
        ))
      )}
    </ViewFrame>
  );
}
