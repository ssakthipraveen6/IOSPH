import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiFetch } from "../api/client";

export interface AssetHit {
  kind: "app" | "host" | "component" | "node_group" | "shared" | "problem" | "change";
  id: string;
  label: string;
  detail: string;
  link: string;
}

const KIND_LABEL: Record<AssetHit["kind"], string> = {
  app: "App",
  host: "Server",
  component: "Component",
  node_group: "Group",
  shared: "Shared",
  problem: "Problem",
  change: "Change",
};

/**
 * Find asset: type a server name, IP, VIP, URL, app, ServiceNow CI, problem id or change number
 * and open its page. Searches the PROD or STG inventory, whichever the toggle shows.
 */
export function FindAsset() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<AssetHit[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(0);
  const navigate = useNavigate();
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2 || term.startsWith("?")) {
      setHits([]);
      setState("idle");
      return;
    }
    let active = true;
    setState("loading");
    const t = setTimeout(() => {
      apiFetch(`/api/search?q=${encodeURIComponent(term)}`)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
        .then((d) => {
          if (!active) return;
          setHits(Array.isArray(d.results) ? d.results : []);
          setSel(0);
          setState("done");
        })
        .catch(() => active && setState("error"));
    }, 250);
    return () => {
      active = false;
      clearTimeout(t);
    };
  }, [q]);

  useEffect(() => {
    function onDown(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  function go(hit: AssetHit) {
    setOpen(false);
    setQ("");
    navigate(hit.link);
  }

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "Escape") setOpen(false);
    else if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setSel((s) => Math.min(s + 1, hits.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => Math.max(s - 1, 0));
    } else if (e.key === "Enter" && q.trim().startsWith("?")) {
      const rest = q.trim().slice(1).trim();
      setOpen(false);
      setQ("");
      navigate(`/logs?q=${encodeURIComponent(rest)}`);
    } else if (e.key === "Enter" && hits[sel]) go(hits[sel]);
  }

  const showList = open && q.trim().length >= 2;

  return (
    <div ref={wrapRef} style={{ position: "relative" }}>
      <input
        type="search"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKey}
        placeholder="Find asset: server, IP, VIP, app, CI or ticket"
        aria-label="Find asset"
        style={{ width: "clamp(160px, 16vw, 240px)", padding: "5px 10px", fontSize: 12, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
      />
      {showList && (
        <ul
          role="listbox"
          aria-label="Matching assets"
          style={{ position: "absolute", top: "calc(100% + 4px)", right: 0, zIndex: 900, width: "100%", maxHeight: 360, overflowY: "auto", margin: 0, padding: 4, listStyle: "none", background: "var(--panel-solid, var(--panel))", border: "1px solid var(--line)", borderRadius: 6, boxShadow: "0 8px 24px rgba(0,0,0,0.18)" }}
        >
          {state === "loading" && hits.length === 0 && <li style={{ padding: "8px 10px", fontSize: 12, color: "var(--muted)" }}>Searching…</li>}
          {state === "error" && <li style={{ padding: "8px 10px", fontSize: 12, color: "var(--crit)" }}>Search is not available right now.</li>}
          {state === "done" && hits.length === 0 && <li style={{ padding: "8px 10px", fontSize: 12, color: "var(--muted)" }}>Nothing matches “{q.trim()}”.</li>}
          {hits.map((h, i) => (
            <li
              key={`${h.kind}:${h.id}`}
              role="option"
              aria-selected={i === sel}
              onMouseEnter={() => setSel(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                go(h);
              }}
              style={{ display: "flex", gap: 8, alignItems: "baseline", padding: "6px 10px", borderRadius: 4, cursor: "pointer", background: i === sel ? "var(--bg)" : "transparent" }}
            >
              <span style={{ flexShrink: 0, width: 70, fontSize: 10, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)" }}>{KIND_LABEL[h.kind] ?? h.kind}</span>
              <span style={{ minWidth: 0 }}>
                <span style={{ display: "block", fontSize: 13, color: "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{h.label}</span>
                <span style={{ display: "block", fontSize: 11, color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{h.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
