import { useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { nodePath } from "../../shared/EntityLink";
import { readApiError } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";

/** Mark SENTINEL's root right or wrong; when wrong, say what the real root was. Verdicts tune correlation. */
export function VerdictPanel({
  problemId,
  verdict,
  actualRoot,
  choices,
  onSaved,
}: {
  problemId: string;
  verdict: string | null;
  actualRoot: string | null;
  choices: string[];
  onSaved: () => void;
}) {
  const [picking, setPicking] = useState(false);
  const [root, setRoot] = useState(actualRoot ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canVerdict = useRole().atLeast("operator");

  async function send(v: "confirmed" | "rejected", actual?: string) {
    setBusy(true);
    setError(null);
    const r = await apiFetch(`/api/problems/${encodeURIComponent(problemId)}/verdict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ verdict: v, actual_root: actual || null }),
    });
    setBusy(false);
    if (!r.ok) {
      setError(await readApiError(r));
      return;
    }
    setPicking(false);
    onSaved();
  }

  const btn = { padding: "4px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel-solid)", color: "var(--text)", cursor: "pointer", fontSize: 12 };
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", fontSize: 13 }}>
      <span>
        Verdict: <strong>{verdict === "confirmed" ? "root is right" : verdict === "rejected" ? "root was wrong" : "not given"}</strong>
        {verdict === "rejected" && actualRoot && <> (real root: {actualRoot})</>}
      </span>
      {canVerdict && (
        <>
          <button type="button" disabled={busy} style={btn} onClick={() => void send("confirmed")}>
            Root is right
          </button>
          <button type="button" disabled={busy} style={btn} onClick={() => setPicking((x) => !x)}>
            Mark the real root
          </button>
        </>
      )}
      {canVerdict && picking && (
        <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <input
            aria-label="Real root"
            list={`roots-${problemId}`}
            value={root}
            onChange={(e) => setRoot(e.target.value)}
            placeholder="component, server, VIP or shared item"
            style={{ padding: "4px 8px", minWidth: 240, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
          />
          <datalist id={`roots-${problemId}`}>
            {choices.map((c) => (
              <option key={c} value={c} />
            ))}
          </datalist>
          <button type="button" disabled={busy || !root.trim()} style={btn} onClick={() => void send("rejected", root.trim())}>
            Save
          </button>
          {nodePath(root.trim()) && (
            <Link to={nodePath(root.trim())!} style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}>
              Open →
            </Link>
          )}
        </span>
      )}
      {error && (
        <span role="alert" style={{ color: "var(--crit)" }}>
          {error}
        </span>
      )}
    </div>
  );
}
