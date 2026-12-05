import { useState } from "react";
import { apiFetch } from "../api/client";

export function AiPanel({ kind, id }: { kind: string; id: string }) {
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function explain() {
    setError(null);
    const r = await apiFetch("/api/explain", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, id }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      setError(d.error ?? "AI unavailable, try again");
      return;
    }
    setText(d.text);
  }

  return (
    <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: "var(--muted)" }}>AI suggestion</span>
        <button type="button" onClick={() => void explain()} style={{ padding: "4px 10px", fontSize: 12 }}>
          Explain
        </button>
      </div>
      {error && <div style={{ color: "var(--warn)", fontSize: 13, marginTop: 6 }}>{error}</div>}
      {text && <div style={{ fontSize: 13, marginTop: 6 }}>{text}</div>}
    </div>
  );
}
