import { createContext, useContext, useState, type ReactNode } from "react";

export interface GlobalScope {
  region: string;
  app: string;
  host: string;
}

interface ScopeContextValue {
  scope: GlobalScope;
  setScope: (next: Partial<GlobalScope>) => void;
  clearScope: () => void;
}

const EMPTY: GlobalScope = { region: "", app: "", host: "" };
const ScopeCtx = createContext<ScopeContextValue>({
  scope: EMPTY,
  setScope: () => {},
  clearScope: () => {},
});

function readUrlScope(): GlobalScope {
  try {
    const p = new URLSearchParams(window.location.search);
    return {
      region: p.get("region") ?? "",
      app: p.get("app") ?? "",
      host: p.get("host") ?? "",
    };
  } catch {
    return EMPTY;
  }
}

function syncUrlScope(s: GlobalScope) {
  try {
    const url = new URL(window.location.href);
    for (const [k, v] of [
      ["region", s.region],
      ["app", s.app],
      ["host", s.host],
    ] as const) {
      if (v) url.searchParams.set(k, v);
      else url.searchParams.delete(k);
    }
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
  } catch {
    // ignore in non-browser contexts
  }
}

export function ScopeProvider({ children }: { children: ReactNode }) {
  const [scope, setRaw] = useState<GlobalScope>(readUrlScope);
  const setScope = (next: Partial<GlobalScope>) => {
    setRaw((prev) => {
      const merged = { ...prev, ...next };
      syncUrlScope(merged);
      return merged;
    });
  };
  const clearScope = () => {
    setRaw(EMPTY);
    syncUrlScope(EMPTY);
  };
  return <ScopeCtx.Provider value={{ scope, setScope, clearScope }}>{children}</ScopeCtx.Provider>;
}

export function useGlobalScope() {
  return useContext(ScopeCtx);
}
