import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "../../api/client";
import { AiPanel } from "../../shared/AiPanel";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { StatusPill } from "../../shared/StatusPill";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle } from "../../shared/styles";
import { useEnv } from "../../shell/EnvContext";
import { SimilarIncidents } from "./SimilarIncidents";

interface IncidentRow extends Record<string, unknown> {
  id: string;
  root: string;
  layer: string;
  confidence: number;
  affected_apps: string[];
  likely_change: string | null;
  started_at: string;
  status: string;
  verdict: string | null;
}

/** Incident history table with app/verdict filters and evidence + AI explanation drawer. */
export function IncidentsView() {
  const env = useEnv();
  const { data, error, loading } = useApi<{ incidents?: IncidentRow[] }>("/api/history");
  const [appFilter, setAppFilter] = useState("");
  const [verdictFilter, setVerdictFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [evidenceHtml, setEvidenceHtml] = useState<string | null>(null);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);

  useEffect(() => {
    setSelectedId(null);
  }, [env]);

  useEffect(() => {
    if (!selectedId) {
      setEvidenceHtml(null);
      setEvidenceError(null);
      return;
    }
    let cancelled = false;
    setEvidenceError(null);
    apiFetch(`/api/problems/${encodeURIComponent(selectedId)}/evidence?format=html`)
      .then(async (r) => {
        if (!r.ok) throw new Error(await readApiError(r));
        return r.text();
      })
      .then((html) => {
        if (!cancelled) setEvidenceHtml(html);
      })
      .catch((err: unknown) => {
        if (!cancelled) setEvidenceError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const incidents = data?.incidents ?? [];
  const filtered = incidents.filter((inc) => {
    if (appFilter.trim() && !inc.affected_apps.some((a) => a.toLowerCase().includes(appFilter.trim().toLowerCase()))) {
      return false;
    }
    if (verdictFilter && (inc.verdict ?? "") !== verdictFilter) {
      return false;
    }
    return true;
  });

  const verdicts = Array.from(new Set(incidents.map((i) => i.verdict).filter((v): v is string => Boolean(v))));

  const evidenceLines = useMemo(() => {
    if (!evidenceHtml) return [];
    if (typeof DOMParser !== "undefined") {
      const doc = new DOMParser().parseFromString(evidenceHtml, "text/html");
      const blocks = Array.from(doc.body.querySelectorAll("h1,h2,h3,p,li,div"))
        .map((el) => el.textContent?.trim() ?? "")
        .filter(Boolean);
      if (blocks.length > 0) return Array.from(new Set(blocks));
      const text = doc.body.textContent?.trim();
      return text ? [text] : [];
    }
    return [evidenceHtml.replace(/<[^>]+>/g, " ").trim()].filter(Boolean);
  }, [evidenceHtml]);

  return (
    <ViewFrame title="Incident History" error={error}>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Filter by app
          <input
            value={appFilter}
            onChange={(e) => setAppFilter(e.target.value)}
            placeholder="app id"
            style={inputStyle}
          />
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Filter by verdict
          <select
            value={verdictFilter}
            onChange={(e) => setVerdictFilter(e.target.value)}
            style={inputStyle}
          >
            <option value="">All verdicts</option>
            {verdicts.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>

      {filtered.length === 0 && !loading ? (
        <EmptyState message="No recorded incidents match the current filters." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={filtered}
            defaultSort={{ key: "started_at", dir: "desc" }}
            onRowClick={(r) => setSelectedId(r.id)}
            columns={[
              { key: "started_at", label: "Started" },
              {
                key: "root",
                label: "Root",
                render: (r) => (r.root.includes("/") ? <EntityLink kind="component" id={r.root} /> : r.root),
              },
              { key: "layer", label: "Layer" },
              {
                key: "affected_apps",
                label: "Affected apps",
                render: (r) => (
                  <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {r.affected_apps.map((a) => (
                      <EntityLink key={a} kind="app" id={a} />
                    ))}
                  </span>
                ),
              },
              { key: "likely_change", label: "Likely change", render: (r) => r.likely_change ?? "—" },
              { key: "verdict", label: "Verdict", render: (r) => r.verdict ?? "—" },
              {
                key: "status",
                label: "Status",
                render: (r) => r.status === "resolved" ? "Resolved" : <StatusPill status="warning" label="Open" />,
              },
            ]}
          />
        </div>
      )}

      {selectedId && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Evidence</h3>
          {evidenceError && <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{evidenceError}</div>}
          {evidenceLines.length > 0 && (
            <div
              style={{
                background: "var(--panel)",
                border: "1px solid var(--line)",
                borderRadius: 8,
                padding: 12,
                fontSize: 13,
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              {evidenceLines.map((line, i) => (
                <div key={i} style={{ fontWeight: i === 0 ? 700 : 400 }}>
                  {line}
                </div>
              ))}
            </div>
          )}
          <SimilarIncidents problemId={selectedId} onOpen={setSelectedId} />
          <AiPanel kind="problem" id={selectedId} />
        </div>
      )}
    </ViewFrame>
  );
}
