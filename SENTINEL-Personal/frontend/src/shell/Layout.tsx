import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { apiFetch, initialEnv, setEnv as setApiEnv } from "../api/client";
import { queryClient } from "../api/queryClient";
import type { User } from "../auth/useSession";
import { EnvContext } from "./EnvContext";
import { Footer } from "./Footer";
import { Header } from "./Header";
import { preloadAllChunks } from "./prefetch";
import { Sidebar } from "./Sidebar";
import { useBootstrap } from "./useBootstrap";
import { useReadiness } from "../shared/readiness";
import { setTimeZone } from "../shared/time";

function envBorderColor(env: string): string {
  if (env === "prod") return "var(--crit)";
  if (env === "stg_demo") return "var(--demo)";
  return "var(--warn)";
}

function readStorage(key: string, fallback: string): string {
  try {
    return window.localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // ignore storage errors
  }
}

interface LayoutProps {
  user: User;
  onSignOut: () => void;
  children: ReactNode;
}

export function Layout({ user, onSignOut, children }: LayoutProps) {
  const narrow = typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(max-width: 768px)").matches
    : false;
  // On a phone the menu starts collapsed so the page has room.
  const [collapsed, setCollapsed] = useState(
    () => narrow || readStorage("sentinel.nav.collapsed", "false") === "true"
  );
  const [theme, setTheme] = useState<"light" | "dark">(() =>
    readStorage("sentinel.theme", "light") === "dark" ? "dark" : "light"
  );
  const [env, setEnv] = useState(() => initialEnv(user.environments));
  const location = useLocation();
  const boot = useBootstrap();
  // Every time on screen uses the install's zone (SENTINEL_UI_TIME_ZONE). Set before the
  // children render, so the first paint already shows it.
  setTimeZone(boot.data?.time_zone);
  // Loaded once for the whole shell: empty tiles and the menu read it from the cache.
  useReadiness(!boot.loading);
  const liveUser = boot.data?.environments
    ? { ...user, environments: boot.data.environments }
    : user;
  const activeMaint = boot.data?.active_maintenance ?? [];
  const maintNotice = boot.data?.maintenance_notice ?? null;

  function changeEnv(next: string) {
    if (next === env) return;
    // Set it for API calls first; query keys include env so cached/fresh data swaps in place.
    setApiEnv(next);
    setEnv(next);
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    writeStorage("sentinel.theme", theme);
  }, [theme]);

  useEffect(() => {
    if (typeof import.meta !== "undefined" && (import.meta as { env?: { MODE?: string } }).env?.MODE === "test") return;
    preloadAllChunks(queryClient);
  }, []);

  useEffect(() => {
    if (typeof import.meta !== "undefined" && (import.meta as { env?: { MODE?: string } }).env?.MODE === "test") return;
    if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
    const rawSeg = location.pathname.split("/").filter(Boolean)[0] ?? "home";
    void apiFetch("/api/audit/view", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ view_id: rawSeg, env }),
    }).catch(() => {});
  }, [location.pathname, env]);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      writeStorage("sentinel.nav.collapsed", String(next));
      return next;
    });
  }

  return (
    <div style={{ height: "100vh", overflow: "hidden", display: "flex", flexDirection: "column" }}>
      <Header
        user={liveUser}
        env={env}
        onEnvChange={changeEnv}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
        onSignOut={onSignOut}
      />
      <div style={{ flex: 1, display: "flex", minHeight: 0, overflow: "hidden" }}>
        <Sidebar collapsed={collapsed} onToggle={toggleCollapsed} userRole={liveUser.role} username={liveUser.username} />
        <EnvContext.Provider value={env}>
          <main
            data-env={env}
            style={{
              flex: 1,
              minWidth: 0,
              padding: narrow ? 12 : 20,
              overflowY: "auto",
              overflowX: "auto",
              borderTop: `3px solid ${envBorderColor(env)}`,
            }}
          >
            {(activeMaint.length > 0 || maintNotice) && (
              <div
                role="status"
                aria-label="Maintenance notification"
                style={{
                  marginBottom: 12,
                  padding: "6px 12px",
                  borderRadius: 6,
                  border: "1px solid var(--warn)",
                  background: "var(--panel)",
                  color: "var(--warn)",
                  fontSize: 12,
                  fontWeight: 600,
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 12,
                }}
              >
                <span>
                  Maintenance active
                  {maintNotice ? `: ${maintNotice}` : ""}
                  {activeMaint.length > 0
                    ? ` — ${activeMaint[0].reason}${activeMaint.length > 1 ? ` (+${activeMaint.length - 1} more)` : ""}`
                    : ""}
                </span>
                <Link to="/maintenance" style={{ color: "var(--warn)", textDecoration: "underline", whiteSpace: "nowrap" }}>
                  View windows
                </Link>
              </div>
            )}
            {env === "stg_demo" && (
              <div
                role="status"
                style={{
                  marginBottom: 12,
                  padding: "6px 12px",
                  borderRadius: 6,
                  border: "1px solid var(--demo)",
                  background: "var(--panel)",
                  color: "var(--demo)",
                  fontSize: 12,
                  fontWeight: 600,
                }}
              >
                Sample data (stg_demo). Nothing here is real, and actions are not run.
              </div>
            )}
            {children}
          </main>
        </EnvContext.Provider>
      </div>
      <Footer />
    </div>
  );
}
