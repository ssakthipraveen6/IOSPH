import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { User } from "../auth/useSession";
import { AskDrawer } from "./AskDrawer";
import { Clocks } from "./Clocks";
import { EnvSwitch } from "./EnvSwitch";
import { FindAsset } from "./FindAsset";
import { Logo } from "./Logo";
import { QuickSearch } from "./QuickSearch";
import { useGlobalScope } from "./ScopeContext";
import { TimeRange } from "./TimeRange";
import { labelFor } from "../shared/labels";

interface HeaderProps {
  user: User;
  env: string;
  onEnvChange: (env: string) => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onSignOut: () => void;
}

export function Header({
  user,
  env,
  onEnvChange,
  theme,
  onToggleTheme,
  onSignOut,
}: HeaderProps) {
  const { scope, clearScope } = useGlobalScope();
  const [params] = useSearchParams();
  const [askOpen, setAskOpen] = useState(params.get("ask") === "1");
  const pinnedLabel = [scope.region, scope.app, scope.host].filter(Boolean).join(" / ");

  useEffect(() => {
    if (params.get("ask") === "1") {
      setAskOpen(true);
    }
  }, [params]);

  const divider = (
    <span
      aria-hidden="true"
      style={{ width: 1, height: 18, background: "var(--line)", flexShrink: 0 }}
    />
  );

  return (
    <header
      style={{
        position: "relative",
        zIndex: 100,
        minHeight: 64,
        flexWrap: "nowrap",
        background: "var(--panel)",
        borderBottom: "1px solid var(--line)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "8px 16px",
        gap: 12,
      }}
    >
      {/* Left: Big Brand + Search + Status */}
      <style>{`@keyframes sentinelStatusDotBlink { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.2; transform: scale(0.85); } }`}</style>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          flexShrink: 0,
          flexWrap: "nowrap",
        }}
      >
        <Link
          to="/home"
          style={{ display: "inline-flex", alignItems: "center", gap: 10, textDecoration: "none", flexShrink: 0 }}
        >
          <Logo height={36} />
          <span style={{ fontWeight: 800, fontSize: 20, letterSpacing: "0.05em", color: "var(--brand)", lineHeight: 1 }}>
            SENTINEL
          </span>
        </Link>
        {divider}
        <QuickSearch />
        <FindAsset />
        {pinnedLabel && (
          <button
            type="button"
            onClick={clearScope}
            title="Clear pinned scope"
            style={{
              height: 28,
              padding: "0 8px",
              fontSize: 12,
              border: "1px solid var(--brand)",
              borderRadius: 4,
              background: "transparent",
              color: "var(--brand)",
              cursor: "pointer",
              whiteSpace: "nowrap",
            }}
          >
            Scope: {pinnedLabel} ×
          </button>
        )}
        <Link
          to="/status"
          data-testid="header-status-link"
          title="Service status for user teams: apps, open problems, planned maintenance"
          style={{
            height: 28,
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: 12,
            fontWeight: 800,
            letterSpacing: "0.03em",
            color: theme === "light" ? "#047857" : "#34d399",
            background: theme === "light" ? "rgba(5, 150, 105, 0.16)" : "rgba(16, 185, 129, 0.18)",
            border: theme === "light" ? "1.5px solid #059669" : "1.5px solid #34d399",
            borderRadius: 999,
            textDecoration: "none",
            padding: "0 11px",
            whiteSpace: "nowrap",
          }}
        >
          <span
            aria-hidden="true"
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: theme === "light" ? "#059669" : "#34d399",
              boxShadow: theme === "light" ? "0 0 6px rgba(5, 150, 105, 0.7)" : "0 0 6px rgba(52, 211, 153, 0.8)",
              display: "inline-block",
              animation: "sentinelStatusDotBlink 1.1s ease-in-out infinite",
            }}
          />
          Status
        </Link>
      </div>

      {/* Right: Timezone Clocks, Time/Env Context, Actions & User */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "nowrap", flexShrink: 0, justifyContent: "flex-end" }}>
        <Clocks />
        {divider}
        <TimeRange />
        <EnvSwitch environments={user.environments} value={env} onChange={onEnvChange} />
        {divider}
        <button
          type="button"
          onClick={() => setAskOpen(true)}
          style={{
            height: 28,
            padding: "0 10px",
            fontSize: 12,
            border: "1px solid var(--brand)",
            borderRadius: 4,
            background: "color-mix(in srgb, var(--brand) 12%, transparent)",
            color: "var(--brand)",
            fontWeight: 600,
            cursor: "pointer",
            whiteSpace: "nowrap",
          }}
        >
          Ask SENTINEL
        </button>
        <button
          type="button"
          onClick={onToggleTheme}
          style={{
            height: 28,
            padding: "0 10px",
            fontSize: 12,
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
            whiteSpace: "nowrap",
          }}
        >
          {theme === "light" ? "Dark" : "Light"}
        </button>
        {divider}
        <span
          title={`${user.display_name} (${labelFor("role", user.role)})`}
          style={{ fontSize: 12.5, whiteSpace: "nowrap" }}
        >
          <span style={{ color: "var(--muted)", fontWeight: 400 }}>Welcome, </span>
          <span style={{ color: "var(--brand)", fontWeight: 700 }}>{user.username}</span>
        </span>
        <button
          type="button"
          onClick={onSignOut}
          style={{
            height: 28,
            padding: "0 10px",
            fontSize: 12,
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
            whiteSpace: "nowrap",
          }}
        >
          Sign out
        </button>
      </div>
      <AskDrawer open={askOpen} onClose={() => setAskOpen(false)} />
    </header>
  );
}
