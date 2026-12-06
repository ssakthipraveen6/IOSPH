import { useState } from "react";
import { apiFetch } from "../../api/client";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";

interface WeightRow {
  name: string;
  current: number;
  right: number;
  wrong: number;
  share: number | null;
  suggested: number | null;
}

export interface TuningResponse {
  days: number;
  verdicts: number;
  confirmed: number;
  rejected: number;
  min_verdicts: number;
  enough: boolean;
  accuracy: number | null;
  weights: WeightRow[];
  changes_suggested: number;
  yaml: string | null;
  missed_roots: { item: string; times: number }[];
}

const WEIGHT_LABEL: Record<string, string> = {
  fan_out: "Other alerting items depend on it",
  started_first: "Its alert started first",
  servicenow_change: "ServiceNow change just before",
  host_file_change: "Watched file changed on its server",
  vip_vs_local: "VIP slow, server fine",
  shared_suspect: "Several alerting apps sit on it",
};

/** Correlation tuning: how often each kind of evidence pointed at the real root, from operators' verdicts. */
export function TuningPanel() {
  const api = useApi<TuningResponse>("/api/correlation/tuning");
  const anomApi = useApi<{ z_threshold?: number; mad_k?: number; ewma_alpha?: number; reset_at?: string }>("/api/anomalies/tuning");
  const [anomStatus, setAnomStatus] = useState<string | null>(null);

  async function resetAnomalyTuning() {
    setAnomStatus(null);
    const r = await apiFetch("/api/anomalies/tuning/reset", { method: "POST" });
    setAnomStatus(r.ok ? "Anomaly tuning reset (audited)." : `HTTP ${r.status}`);
    if (r.ok) anomApi.reload();
  }

  return (
    <>
    <Tile
      title="Correlation tuning"
      state={api}
      minHeight={120}
      empty="No verdicts yet. Mark problems right or wrong on the Correlation page and suggestions appear here."
      isEmpty={(d) => !d.verdicts}
    >
      {(d) => (
        <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
          <div>
            {d.verdicts} verdicts in the last {d.days} days: {d.confirmed} right, {d.rejected} wrong
            {d.accuracy !== null && <> ({Math.round(d.accuracy * 100)}% right)</>}.
            {!d.enough && <> Suggestions appear after {d.min_verdicts} verdicts.</>}
          </div>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead>
              <tr style={{ textAlign: "left", color: "var(--muted)", fontSize: 12 }}>
                <th style={{ padding: 4 }}>Evidence</th>
                <th style={{ padding: 4 }}>Right</th>
                <th style={{ padding: 4 }}>Wrong</th>
                <th style={{ padding: 4 }}>Weight now</th>
                <th style={{ padding: 4 }}>Suggested</th>
              </tr>
            </thead>
            <tbody>
              {d.weights.map((w) => (
                <tr key={w.name} style={{ borderTop: "1px solid var(--line)" }}>
                  <td style={{ padding: 4 }}>{WEIGHT_LABEL[w.name] ?? w.name}</td>
                  <td style={{ padding: 4 }}>{w.right}</td>
                  <td style={{ padding: 4 }}>{w.wrong}</td>
                  <td style={{ padding: 4 }}>{w.current}</td>
                  <td style={{ padding: 4, fontWeight: w.suggested !== null && w.suggested !== w.current ? 600 : 400 }}>
                    {w.suggested ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.yaml && (
            <div>
              <div style={{ marginBottom: 4 }}>Paste into inventory/correlation.yaml (reviewed like any inventory change):</div>
              <pre style={{ margin: 0, padding: 8, background: "var(--panel-solid)", border: "1px solid var(--line)", borderRadius: 4, fontSize: 12 }}>{d.yaml}</pre>
            </div>
          )}
          {d.missed_roots.length > 0 && (
            <div>
              Real roots SENTINEL missed most:{" "}
              {d.missed_roots.map((m) => `${m.item} (${m.times})`).join(", ")}. Check that their links are in the inventory.
            </div>
          )}
        </div>
      )}
    </Tile>
    <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 13 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <strong>Anomaly detector tuning</strong>
        <button
          type="button"
          onClick={() => void resetAnomalyTuning()}
          style={{ padding: "4px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
        >
          Reset anomaly tuning
        </button>
      </div>
      {anomApi.data && (
        <div style={{ color: "var(--muted)", fontSize: 12 }}>
          Z-threshold: {anomApi.data.z_threshold ?? "—"} · MAD k: {anomApi.data.mad_k ?? "—"} · EWMA alpha: {anomApi.data.ewma_alpha ?? "—"}
        </div>
      )}
      {anomStatus && <div style={{ fontSize: 12, color: "var(--ok)" }}>{anomStatus}</div>}
    </div>
    </>
  );
}
