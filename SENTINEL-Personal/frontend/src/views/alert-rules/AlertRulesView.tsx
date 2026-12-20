import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { readApiError, useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle } from "../../shared/styles";

interface RuleRow extends Record<string, unknown> {
  id: string;
  name: string;
  kind: string;
  severity: string;
  query: string;
  op?: string;
  threshold?: number;
  for_s?: number;
  scope?: Record<string, string>;
}

type Kind = "threshold" | "absence" | "log";

function ruleColumns() {
  return [
    { key: "name", label: "Name" },
    { key: "kind", label: "Kind" },
    { key: "severity", label: "Severity" },
    {
      key: "query",
      label: "Condition",
      render: (r: RuleRow) => (
        <code style={{ fontSize: 12 }}>
          {r.query} {r.op ?? ""} {r.threshold ?? ""}
          {r.for_s ? ` for ${r.for_s}s` : ""}
        </code>
      ),
    },
    { key: "scope", label: "Scope", render: (r: RuleRow) => Object.values(r.scope ?? {}).join(", ") },
  ];
}

export function AlertRulesView() {
  const [params] = useSearchParams();
  const canEdit = useRole().atLeast("operator");
  const { data, error, loading, reload } = useApi<{ rules?: RuleRow[]; builtin?: RuleRow[] }>("/api/alerts/rules");
  const rules = data?.rules ?? [];
  const builtin = data?.builtin ?? [];
  const [showForm, setShowForm] = useState(params.has("kind"));
  const [kind, setKind] = useState<Kind>((params.get("kind") as Kind) || "threshold");
  const [name, setName] = useState(params.get("q") ? `Log lines matching "${params.get("q")}"` : "");
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [app, setApp] = useState("");
  const [op, setOp] = useState(">");
  const [threshold, setThreshold] = useState(kind === "log" ? "5" : "0");
  const [forS, setForS] = useState(kind === "log" ? "0" : "300");
  const [severity, setSeverity] = useState("warning");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [backtestText, setBacktestText] = useState<string | null>(null);

  async function backtestRule() {
    setBacktestText(null);
    const r = await apiFetch("/api/alerts/rules/backtest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: name || "preview",
        kind,
        query,
        op,
        threshold: Number(threshold),
        for_s: Number(forS),
        severity,
        scope: app ? { app } : {},
      }),
    });
    const d = await r.json().catch(() => ({}));
    setBacktestText(r.ok ? `Backtest: ${d.matches ?? d.count ?? 0} historical matches` : d.detail ?? `HTTP ${r.status}`);
  }

  async function save() {
    setMessage(null);
    const r = await apiFetch("/api/alerts/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        kind,
        query,
        op,
        threshold: Number(threshold),
        for_s: Number(forS),
        severity,
        scope: app ? { app } : {},
      }),
    });
    if (!r.ok) {
      setMessage({ ok: false, text: await readApiError(r) });
      return;
    }
    setMessage({ ok: true, text: "Rule saved. The worker picks it up within a minute." });
    setShowForm(false);
    reload();
  }

  return (
    <ViewFrame
      title="Alert rules"
      loading={loading && !data}
      error={error}
      actions={
        canEdit && !showForm && (
          <button type="button" onClick={() => setShowForm(true)} style={{ ...inputStyle, cursor: "pointer" }}>
            Add rule
          </button>
        )
      }
    >

      {message && (
        <div role="status" style={{ fontSize: 13, color: message.ok ? "var(--ok)" : "var(--crit)" }}>
          {message.text}
        </div>
      )}

      {canEdit && showForm && (
        <form
          aria-label="New alert rule"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
          style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))", gap: 10, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}
        >
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} style={inputStyle} required minLength={3} />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Kind
            <select value={kind} onChange={(e) => setKind(e.target.value as Kind)} style={inputStyle}>
              <option value="threshold">Metric threshold (PromQL)</option>
              <option value="absence">Metric missing (PromQL)</option>
              <option value="log">Log lines matching text (last 5 min)</option>
            </select>
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12, gridColumn: "1 / -1" }}>
            {kind === "log" ? "Text to match in log lines" : "PromQL query"}
            <input value={query} onChange={(e) => setQuery(e.target.value)} style={inputStyle} required />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            App id (optional)
            <input value={app} onChange={(e) => setApp(e.target.value)} placeholder="jenkins" style={inputStyle} />
          </label>
          {kind !== "absence" && (
            <>
              <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
                Fires when value is
                <select value={op} onChange={(e) => setOp(e.target.value)} style={inputStyle}>
                  <option value=">">above</option>
                  <option value=">=">at or above</option>
                  <option value="<">below</option>
                  <option value="<=">at or below</option>
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
                {kind === "log" ? "Number of lines" : "Threshold"}
                <input type="number" value={threshold} onChange={(e) => setThreshold(e.target.value)} style={inputStyle} />
              </label>
            </>
          )}
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            For (seconds)
            <input type="number" min={0} value={forS} onChange={(e) => setForS(e.target.value)} style={inputStyle} />
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            Severity
            <select value={severity} onChange={(e) => setSeverity(e.target.value)} style={inputStyle}>
              <option value="warning">Warning</option>
              <option value="critical">Critical</option>
            </select>
          </label>
          <div style={{ display: "flex", gap: 8, alignItems: "end" }}>
            <button type="submit" style={{ ...inputStyle, background: "var(--brand)", color: "#fff", border: "none", cursor: "pointer" }}>
              Save rule
            </button>
            <button type="button" onClick={() => void backtestRule()} style={{ ...inputStyle, cursor: "pointer" }}>
              Test this rule
            </button>
            <button type="button" onClick={() => setShowForm(false)} style={{ ...inputStyle, cursor: "pointer" }}>
              Cancel
            </button>
          </div>
          {backtestText && <div style={{ gridColumn: "1 / -1", fontSize: 12, color: "var(--muted)" }}>{backtestText}</div>}
        </form>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Custom rules ({rules.length})</h3>
      {rules.length === 0 ? (
        <div style={{ color: "var(--muted)", fontSize: 13 }}>No custom rules yet.</div>
      ) : (
        <DataTable rows={rules} columns={ruleColumns()} />
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Built-in rules ({builtin.length})</h3>
      <div style={{ color: "var(--muted)", fontSize: 12 }}>
        These come from the app packs, the key signals in each app's YAML, and the shared LDAP and SSO checks. Switch an
        app off in Features to silence its rules.
      </div>
      <DataTable rows={builtin} columns={ruleColumns()} />
    </ViewFrame>
  );
}
