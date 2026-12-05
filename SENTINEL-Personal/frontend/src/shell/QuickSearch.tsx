import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { queryClient } from "../api/queryClient";
import { schedulePrefetchView } from "./prefetch";
import { openPages, useNavConfig } from "./useNavConfig";

const box = {
  display: "inline-flex",
  alignItems: "center",
  gap: 6,
  padding: "4px 10px",
  fontSize: 12,
  border: "1px solid var(--line)",
  borderRadius: 4,
  background: "transparent",
  color: "var(--muted)",
  cursor: "pointer",
} as const;

const kbd = {
  fontFamily: "monospace",
  fontSize: 10,
  padding: "0 4px",
  border: "1px solid var(--line)",
  borderRadius: 3,
  color: "var(--text)",
} as const;

/** Quick search: Ctrl+K (or ⌘K) opens a list of every page; type to filter, Enter to open. */
export function QuickSearch() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const navigate = useNavigate();
  const { maxPhase, viewsOff } = useNavConfig();
  const inputRef = useRef<HTMLInputElement>(null);
  const viewsKey = [...viewsOff].sort().join(",");

  const pages = useMemo(() => openPages(maxPhase, viewsOff), [maxPhase, viewsKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase();
    if (!n) return pages;
    // Pages whose name has a word starting with the text come first ("lic" finds Licences before Applications).
    const wordStart = (p: { label: string }) => p.label.toLowerCase().split(/[^a-z0-9]+/).some((w) => w.startsWith(n));
    const hits = pages.filter((p) => p.label.toLowerCase().includes(n) || p.group.toLowerCase().includes(n) || p.id.includes(n));
    return [...hits.filter(wordStart), ...hits.filter((p) => !wordStart(p))];
  }, [pages, q]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (open) {
      setQ("");
      setSel(0);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open]);

  function go(id: string) {
    setOpen(false);
    navigate(`/${id}`);
  }

  function onInputKey(e: React.KeyboardEvent) {
    if (e.key === "Escape") setOpen(false);
    else if (e.key === "ArrowDown") {
      e.preventDefault();
      setSel((s) => Math.min(s + 1, shown.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => Math.max(s - 1, 0));
    } else if (e.key === "Enter" && shown[sel]) go(shown[sel].id);
  }

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} style={box} title="Jump to any page (Ctrl+K)">
        <span aria-hidden>⌕</span>
        <span>Quick search</span>
        <kbd style={kbd}>Ctrl K</kbd>
      </button>
      {open && (
        <div
          onClick={() => setOpen(false)}
          style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.35)", zIndex: 1000, display: "flex", alignItems: "flex-start", justifyContent: "center", paddingTop: "12vh" }}
        >
          <div
            role="dialog"
            aria-label="Quick search"
            onClick={(e) => e.stopPropagation()}
            style={{ width: "min(520px, calc(100vw - 32px))", maxHeight: "60vh", display: "flex", flexDirection: "column", background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, boxShadow: "0 12px 32px rgba(0,0,0,0.25)", overflow: "hidden" }}
          >
            <input
              ref={inputRef}
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setSel(0);
              }}
              onKeyDown={onInputKey}
              placeholder="Go to page…"
              aria-label="Go to page"
              style={{ padding: "12px 14px", fontSize: 14, border: "none", borderBottom: "1px solid var(--line)", outline: "none", background: "transparent", color: "var(--text)" }}
            />
            <ul role="listbox" style={{ listStyle: "none", margin: 0, padding: 4, overflowY: "auto" }}>
              {shown.length === 0 && <li style={{ padding: "10px 12px", color: "var(--muted)", fontSize: 13 }}>No page matches.</li>}
              {shown.map((p, i) => (
                <li
                  key={p.id}
                  role="option"
                  aria-selected={i === sel}
                  onMouseEnter={() => {
                    setSel(i);
                    schedulePrefetchView(p.id, queryClient);
                  }}
                  onFocus={() => schedulePrefetchView(p.id, queryClient)}
                  onClick={() => go(p.id)}
                  style={{ display: "flex", justifyContent: "space-between", padding: "8px 12px", borderRadius: 4, cursor: "pointer", fontSize: 13, color: "var(--text)", background: i === sel ? "var(--bg)" : "transparent" }}
                >
                  <span>{p.label}</span>
                  <span style={{ color: "var(--muted)", fontSize: 11 }}>{p.group}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </>
  );
}
