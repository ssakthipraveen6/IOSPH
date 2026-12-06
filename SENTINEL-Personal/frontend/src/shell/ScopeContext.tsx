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

export function ScopeProvider({ children }: { children: ReactNode }) {
  const [scope, setRaw] = useState<GlobalScope>(EMPTY);
  const setScope = (next: Partial<GlobalScope>) => setRaw((prev) => ({ ...prev, ...next }));
  const clearScope = () => setRaw(EMPTY);
  return <ScopeCtx.Provider value={{ scope, setScope, clearScope }}>{children}</ScopeCtx.Provider>;
}

export function useGlobalScope() {
  return useContext(ScopeCtx);
}
