import type { User } from "../auth/useSession";
import { Clocks } from "./Clocks";
import { EnvSwitch } from "./EnvSwitch";
import { FindAsset } from "./FindAsset";
import { Logo } from "./Logo";
import { QuickSearch } from "./QuickSearch";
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
        <span style={{ fontSize: 13, color: "var(--muted)" }}>{user.display_name}</span>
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
