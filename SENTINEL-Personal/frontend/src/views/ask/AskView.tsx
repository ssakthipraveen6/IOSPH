import { useState } from "react";
import { apiFetch } from "../../api/client";

export function AskView() {
  const [q, setQ] = useState("");
  const [answer, setAnswer] = useState<string | null>(null);

  async function submit() {
    const r = await apiFetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }),
    });
    if (r.ok) {
      const d = await r.json();
      setAnswer(d.text);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, maxWidth: 680 }}>
      <h2 style={{ margin: 0, fontSize: 18 }}>Ask SENTINEL</h2>
      <div style={{ display: "flex", gap: 8 }}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Ask a read-only question…"
          style={{ flex: 1, padding: 8, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
        />
        <button type="button" onClick={() => void submit()} style={{ padding: "8px 14px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}>
          Ask
        </button>
      </div>
      {answer && (
        <div style={{ padding: 12, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 13 }}>
          <strong>AI suggestion:</strong> {answer}
        </div>
      )}
    </div>
  );
}
