import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useSetSearchParam } from "./useSearchParam";

export interface TabItem {
  id: string;
  label: string;
  badge?: string | number;
}

interface TabsProps {
  tabs: TabItem[];
  defaultTab: string;
  paramName?: string;
  children?: (activeTab: string) => ReactNode;
}

/** Shared URL-synced tab strip using `?tab=` (omitting the default tab from the URL). */
export function Tabs({ tabs, defaultTab, paramName = "tab", children }: TabsProps) {
  const [params] = useSearchParams();
  const setParam = useSetSearchParam([defaultTab]);
  const raw = params.get(paramName) ?? "";
  const active = tabs.some((t) => t.id === raw) ? raw : defaultTab;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        role="tablist"
        style={{
          display: "flex",
          gap: 6,
          flexWrap: "wrap",
          borderBottom: "1px solid var(--line)",
          paddingBottom: 8,
        }}
      >
        {tabs.map((t) => {
          const isActive = t.id === active;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setParam(paramName, t.id === defaultTab ? null : t.id)}
              style={{
                padding: "6px 12px",
                borderRadius: 6,
                border: `1px solid ${isActive ? "var(--brand)" : "var(--line)"}`,
                background: isActive ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                color: isActive ? "var(--brand)" : "var(--text)",
                fontWeight: isActive ? 700 : 500,
                fontSize: 13,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              <span>{t.label}</span>
              {t.badge !== undefined && (
                <span
                  style={{
                    fontSize: 11,
                    padding: "1px 6px",
                    borderRadius: 999,
                    background: "var(--bg)",
                    border: "1px solid var(--line)",
                    color: "var(--muted)",
                  }}
                >
                  {t.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {children ? children(active) : null}
    </div>
  );
}
