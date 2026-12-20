import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useSearchParams } from "react-router-dom";
import { apiFetch } from "../api/client";
import { useTimeRange } from "../shared/useTimeRange";
import { useGlobalScope } from "./ScopeContext";
import { formatTime } from "../shared/time";

interface AskDrawerProps {
  open: boolean;
  onClose: () => void;
}

/** Slide-over Ask SENTINEL drawer accessible from the header on every page. */
export function AskDrawer({ open, onClose }: AskDrawerProps) {
  const [q, setQ] = useState("");
  const [history, setHistory] = useState<Array<{ q: string; a: string; at: string }>>([]);
  const [err, setErr] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const { scope } = useGlobalScope();
  const { from, to, key } = useTimeRange();
  const location = useLocation();
  const [params, setParams] = useSearchParams();

  const routeAppMatch = /^\/apps\/([^/]+)/.exec(location.pathname);
  const activeApp = (routeAppMatch ? decodeURIComponent(routeAppMatch[1]) : null) || scope.app || params.get("app") || undefined;

  const suggestions = [
    ...(activeApp ? [`Why is ${activeApp} unhealthy?`] : []),
    "What is degraded or critical right now?",
    "Which shared infrastructure has the largest blast radius?",
    "Summarize open P1/P2 problems and recent changes",
  ];

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") handleClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  function handleClose() {
    if (params.has("ask")) {
      const next = new URLSearchParams(params);
      next.delete("ask");
      setParams(next, { replace: true });
    }
    onClose();
  }

  async function submit(overrideQuestion?: string) {
    const prompt = (overrideQuestion ?? q).trim();
    if (!prompt) return;
    setAsking(true);
    setErr(null);
    try {
      const r = await apiFetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: prompt,
          app: activeApp,
          range: key,
          from: from.toISOString(),
          to: to.toISOString(),
        }),
      });
      if (!r.ok) {
        setErr(`Request failed (HTTP ${r.status})`);
        return;
      }
      const d = (await r.json()) as { text?: string };
      setHistory((prev) => [
        ...prev,
        { q: prompt, a: d.text ?? "", at: formatTime(new Date(), "time") },
      ]);
      if (!overrideQuestion) setQ("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to ask SENTINEL");
    } finally {
      setAsking(false);
    }
  }

  if (!open) return null;

  const drawer = (
    <div
      role="dialog"
      aria-label="Ask SENTINEL"
      onClick={handleClose}
      style={{
        position: "fixed",
        inset: 0,
        height: "100vh",
        background: "rgba(0, 0, 0, 0.45)",
        display: "flex",
        justifyContent: "flex-end",
        zIndex: 1000,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: expanded ? "min(860px, 94vw)" : 520,
          maxWidth: "94vw",
          height: "100%",
          background: "var(--panel-solid, var(--panel))",
          borderLeft: "1px solid var(--line)",
          padding: 20,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          overflowY: "auto",
          transition: "width 140ms ease",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>Ask SENTINEL</h2>
            <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>
              Scope: {activeApp ? `app=${activeApp}` : "all apps"} · range={key}
            </div>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            {history.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setHistory([]);
                  setErr(null);
                }}
                style={{ padding: "4px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "transparent", color: "var(--muted)", cursor: "pointer", fontSize: 12 }}
              >
                Clear
              </button>
            )}
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              style={{ padding: "4px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "transparent", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
            >
              {expanded ? "Compact" : "Expand"}
            </button>
            <button
              type="button"
              onClick={handleClose}
              style={{ padding: "4px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "transparent", color: "var(--text)", cursor: "pointer", fontSize: 12 }}
            >
              Close
            </button>
          </div>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              disabled={asking}
              onClick={() => {
                setQ(s);
                void submit(s);
              }}
              style={{
                padding: "4px 9px",
                borderRadius: 999,
                border: "1px solid var(--line)",
                background: "var(--panel)",
                color: "var(--text)",
                fontSize: 11.5,
                cursor: "pointer",
                textAlign: "left",
              }}
            >
              {s}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", gap: 8 }}>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void submit();
            }}
            placeholder="Ask a read-only question…"
            style={{ flex: 1, padding: 8, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
          />
          <button
            type="button"
            disabled={asking}
            onClick={() => void submit()}
            style={{ padding: "8px 14px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer", fontWeight: 600 }}
          >
            {asking ? "Asking…" : "Ask"}
          </button>
        </div>

        {err && (
          <div role="alert" style={{ padding: 10, borderRadius: 6, border: "1px solid var(--crit)", color: "var(--crit)", fontSize: 12 }}>
            {err}
          </div>
        )}

        <div style={{ display: "flex", flexDirection: "column", gap: 10, flex: 1, overflowY: "auto" }}>
          {history.map((item, idx) => (
            <div key={idx} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ alignSelf: "flex-end", maxWidth: "88%", padding: "8px 12px", borderRadius: 8, background: "color-mix(in srgb, var(--brand) 14%, transparent)", fontSize: 12.5 }}>
                <div style={{ fontWeight: 600 }}>{item.q}</div>
                <div style={{ fontSize: 10.5, color: "var(--muted)", marginTop: 2 }}>{item.at}</div>
              </div>
              <div style={{ padding: 12, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, fontSize: 13, lineHeight: 1.5, whiteSpace: "pre-wrap" }}>
                <strong>AI suggestion:</strong>
                {"\n"}
                {item.a}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(drawer, document.body) : drawer;
}
