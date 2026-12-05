import { useEffect, useState } from "react";
import { apiFetch } from "../../api/client";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { TuningPanel } from "./TuningPanel";

// Matches POST /api/settings/preflight: one row per network flow SENTINEL needs.
interface PreflightItem {
  flow: string;
  ok: boolean;
  state: string;
  detail: string;
  ms: number;
}

export function SettingsView() {
  const settingsApi = useApi<{ connections?: { ai_url?: string; servicenow_url?: string; jenkins_url?: string } }>("/api/settings");
  const [aiUrl, setAiUrl] = useState("");
  const [snowUrl, setSnowUrl] = useState("");
  const [jenkinsUrl, setJenkinsUrl] = useState("");
  const [results, setResults] = useState<PreflightItem[]>([]);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const conn = settingsApi.data?.connections;
    if (!conn) return;
    setAiUrl(conn.ai_url ?? "");
    setSnowUrl(conn.servicenow_url ?? "");
    setJenkinsUrl(conn.jenkins_url ?? "");
  }, [settingsApi.data]);

  async function save() {
    setSaved(false);
    const r = await apiFetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        connections: { ai_url: aiUrl, servicenow_url: snowUrl, jenkins_url: jenkinsUrl },
      }),
    });
    if (r.ok) setSaved(true);
  }

  async function runCheck() {
    const r = await apiFetch("/api/settings/preflight", { method: "POST" });
    if (r.ok) {
      const d = await r.json();
      setResults(d.results ?? []);
    }
  }

  return (
    <ViewFrame title="Settings" loading={settingsApi.loading && !settingsApi.data} error={settingsApi.error}>
      <div style={{ display: "flex", flexDirection: "column", gap: 14, maxWidth: 640 }}>
      <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
        AI API URL
        <input value={aiUrl} onChange={(e) => setAiUrl(e.target.value)} style={{ padding: 8, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
      </label>
      <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
        ServiceNow URL
        <input value={snowUrl} onChange={(e) => setSnowUrl(e.target.value)} style={{ padding: 8, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
      </label>
      <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
        Jenkins URL
        <input value={jenkinsUrl} onChange={(e) => setJenkinsUrl(e.target.value)} style={{ padding: 8, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
      </label>
      <div style={{ display: "flex", gap: 8 }}>
        <button type="button" onClick={() => void save()} style={{ padding: "8px 14px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}>
          Save
        </button>
        <button type="button" onClick={() => void runCheck()} style={{ padding: "8px 14px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}>
          Run preflight check
        </button>
        {saved && <span style={{ color: "var(--ok)", fontSize: 13, alignSelf: "center" }}>Saved</span>}
      </div>
      {results.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {results.map((r) => (
            <div key={r.flow} style={{ padding: 8, border: "1px solid var(--line)", borderRadius: 4, color: r.ok ? "var(--ok)" : "var(--crit)", fontSize: 13 }}>
              {r.flow} ({r.detail}): {r.ok ? `OK (${Math.round(r.ms)} ms)` : r.state}
            </div>
          ))}
        </div>
      )}
      <TuningPanel />
      </div>
    </ViewFrame>
  );
}
