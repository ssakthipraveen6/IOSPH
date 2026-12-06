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
  const logRulesApi = useApi<{ rules?: Array<{ id?: string; name?: string; pattern?: string }> }>("/api/logs/rules");
  const [ruleName, setRuleName] = useState("");
  const [rulePattern, setRulePattern] = useState("");
  const [sampleLine, setSampleLine] = useState("");
  const [fieldTestResult, setFieldTestResult] = useState<string | null>(null);

  async function addLogRule() {
    if (!ruleName.trim() || !rulePattern.trim()) return;
    const r = await apiFetch("/api/logs/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: ruleName.trim(), pattern: rulePattern.trim() }),
    });
    if (r.ok) {
      setRuleName("");
      setRulePattern("");
      logRulesApi.reload();
    }
  }

  async function testLogField() {
    setFieldTestResult(null);
    const r = await apiFetch("/api/logs/fields/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pattern: rulePattern, sample: sampleLine }),
    });
    const d = await r.json().catch(() => ({}));
    setFieldTestResult(r.ok ? JSON.stringify(d) : d.detail ?? `HTTP ${r.status}`);
  }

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

      <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ fontSize: 14, fontWeight: 700 }}>Log parsing rules &amp; field test</div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
          <input placeholder="Rule name" value={ruleName} onChange={(e) => setRuleName(e.target.value)} style={{ padding: 6, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
          <input placeholder="Regex / field pattern" value={rulePattern} onChange={(e) => setRulePattern(e.target.value)} style={{ padding: 6, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
        </div>
        <input placeholder="Sample log line to test" value={sampleLine} onChange={(e) => setSampleLine(e.target.value)} style={{ padding: 6, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" onClick={() => void addLogRule()} style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer", fontSize: 12 }}>Add log rule</button>
          <button type="button" onClick={() => void testLogField()} style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer", fontSize: 12 }}>Test field extraction</button>
        </div>
        {fieldTestResult && <div style={{ fontSize: 12, color: "var(--muted)" }}>{fieldTestResult}</div>}
        {(logRulesApi.data?.rules ?? []).length > 0 && (
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            Active rules: {(logRulesApi.data?.rules ?? []).map((r) => r.name ?? r.id).join(", ")}
          </div>
        )}
      </div>
      </div>
    </ViewFrame>
  );
}
