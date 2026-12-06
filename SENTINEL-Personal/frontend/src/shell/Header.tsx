import type { User } from "../auth/useSession";
import { Clocks } from "./Clocks";
import { EnvSwitch } from "./EnvSwitch";
import { FindAsset } from "./FindAsset";
import { Logo } from "./Logo";
import { QuickSearch } from "./QuickSearch";
import { useGlobalScope } from "./ScopeContext";
import { TimeRange } from "./TimeRange";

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
  const pinnedLabel = [scope.region, scope.app, scope.host].filter(Boolean).join(" / ");

  return (
    <header
      style={{
        minHeight: 52,
        flexWrap: "wrap",
        rowGap: 6,
        background: "var(--panel)",
        borderBottom: "1px solid var(--line)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "0 16px",
        gap: 16,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap", minWidth: 0 }}>
        <Logo />
        <span style={{ fontWeight: 700, fontSize: 16, letterSpacing: "0.04em", color: "var(--brand)" }}>
          SENTINEL
        </span>
        <Clocks />
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <QuickSearch />
        <FindAsset />
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        {pinnedLabel && (
          <button
            type="button"
            onClick={clearScope}
            title="Clear pinned scope"
            style={{
              padding: "3px 8px",
              fontSize: 12,
              border: "1px solid var(--brand)",
              borderRadius: 4,
              background: "transparent",
              color: "var(--brand)",
              cursor: "pointer",
            }}
          >
            Scope: {pinnedLabel} ×
          </button>
        )}
        <TimeRange />
        <EnvSwitch environments={user.environments} value={env} onChange={onEnvChange} />
        <button
          type="button"
          onClick={onToggleTheme}
          style={{
            padding: "4px 10px",
            fontSize: 12,
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
          }}
        >
          {theme === "light" ? "Dark" : "Light"}
        </button>
        <span
          title={`${user.display_name} (${user.role})`}
          style={{ fontSize: 13, color: "var(--text)", fontWeight: 500 }}
        >
          Welcome, {user.username}
        </span>
        <button
          type="button"
          onClick={onSignOut}
          style={{
            padding: "4px 10px",
            fontSize: 12,
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
          }}
        >
          Sign out
        </button>
      </div>
    </header>
  );
}
