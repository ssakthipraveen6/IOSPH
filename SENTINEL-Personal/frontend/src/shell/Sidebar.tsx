import { NavLink } from "react-router-dom";
import { queryClient } from "../api/queryClient";
import { NAV } from "./nav";
import { NavIcon } from "./NavIcons";
import { schedulePrefetchView } from "./prefetch";
import { useNavConfig } from "./useNavConfig";
import { STATE_LABEL, useCachedReadiness } from "../shared/readiness";

interface SidebarProps {
  collapsed: boolean;
  onToggle: () => void;
  maxPhase?: number;
  viewsOff?: string[];
}

export function Sidebar({ collapsed, onToggle, maxPhase, viewsOff }: SidebarProps) {
  const { maxPhase: effectiveMaxPhase, viewsOff: effectiveViewsOff } = useNavConfig(maxPhase, viewsOff);
  const readiness = useCachedReadiness();
  return (
    <aside
      style={{
        width: collapsed ? 56 : 220,
        flexShrink: 0,
        background: "var(--panel)",
        borderRight: "1px solid var(--line)",
        display: "flex",
        flexDirection: "column",
        padding: "12px 8px",
        gap: 12,
        overflowY: "auto",
      }}
    >
      <button
        type="button"
        onClick={onToggle}
        aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
        style={{
          alignSelf: collapsed ? "center" : "flex-end",
          background: "transparent",
          border: "1px solid var(--line)",
          borderRadius: 4,
          color: "var(--muted)",
          padding: "2px 8px",
          cursor: "pointer",
          fontSize: 12,
        }}
      >
        {collapsed ? "»" : "«"}
      </button>

      {NAV.map((group) => (
        <div key={group.group} style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {!collapsed && (
            <div
              style={{
                fontSize: 11,
                fontWeight: 700,
                textTransform: "uppercase",
                color: "var(--muted)",
                padding: "4px 8px",
              }}
            >
              {group.group}
            </div>
          )}
          {group.items
            .filter((item) => !effectiveViewsOff.has(item.id))
            .map((item) => {
            if (item.phase > effectiveMaxPhase) {
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-disabled="true"
                  title={`Coming in phase ${item.phase}`}
                  style={{
                    textAlign: "left",
                    padding: "6px 8px",
                    border: "none",
                    background: "transparent",
                    color: "var(--muted)",
                    opacity: 0.5,
                    fontSize: 13,
                    cursor: "not-allowed",
                    borderRadius: 4,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: collapsed ? "center" : "flex-start",
                    gap: 8,
                  }}
                >
                  <NavIcon id={item.id} />
                  {!collapsed && <span>{item.label}</span>}
                </button>
              );
            }
            return (
              <NavLink
                key={item.id}
                to={`/${item.id}`}
                title={collapsed ? item.label : undefined}
                aria-label={collapsed ? item.label : undefined}
                onMouseEnter={() => schedulePrefetchView(item.id, queryClient)}
                onFocus={() => schedulePrefetchView(item.id, queryClient)}
                style={({ isActive }) => ({
                  padding: "6px 8px",
                  borderRadius: 4,
                  fontSize: 13,
                  fontWeight: isActive ? 600 : 400,
                  background: isActive ? "var(--brand)" : "transparent",
                  color: isActive ? "var(--brand-ink)" : "var(--text)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: collapsed ? "center" : "flex-start",
                  gap: 8,
                })}
              >
                <NavIcon id={item.id} />
                {!collapsed && <span>{item.label}</span>}
                {!collapsed && <ReadinessDot view={readiness?.summary.views[item.id]} />}
              </NavLink>
            );
          })}
        </div>
      ))}
    </aside>
  );
}

function ReadinessDot({ view }: { view?: { state: keyof typeof STATE_LABEL; label: string; reason: string } }) {
  if (!view || view.state === "ok" || view.state === "off") return null;
  return (
    <span
      data-testid="readiness-dot"
      title={`${STATE_LABEL[view.state]}: ${view.label}. ${view.reason}`}
      aria-hidden="true"
      style={{ marginLeft: "auto", width: 7, height: 7, borderRadius: 4, background: "var(--warn)", flexShrink: 0 }}
    />
  );
}
