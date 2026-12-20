import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { MiniSparkline } from "./MiniSparkline";
import { Skeleton } from "./Skeleton";
import { toneVar, type KpiTone } from "./status";

export type { KpiTone };

export interface KpiCardItem {
  label: string;
  value: string | number;
  sublabel?: string;
  tone?: KpiTone;
  to?: string;
  icon?: ReactNode;
  delta?: string;
  deltaGood?: boolean;
  trend?: number[];
}

/** Tactile glassmorphic KPI stat strip with colored top accent borders and optional drill-down links. */
export function KpiStrip({ items }: { items: KpiCardItem[] }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(185px, 1fr))", gap: 10 }}>
      {items.map((item) => {
        const accent = toneVar(item.tone);
        const content = (
          <div
            className="kpi-card"
            style={{
              borderTop: `3px solid ${accent}`,
              display: "flex",
              flexDirection: "column",
              gap: 4,
              height: "100%",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase", color: "var(--muted)" }}>
                {item.icon && <span style={{ display: "inline-flex", alignItems: "center" }}>{item.icon}</span>}
                <span>{item.label}</span>
              </div>
              {item.delta && (
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    color:
                      item.deltaGood === true
                        ? "var(--ok)"
                        : item.deltaGood === false
                          ? "var(--crit)"
                          : "var(--muted)",
                  }}
                >
                  {item.delta}
                </span>
              )}
            </div>
            <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
              <div style={{ fontSize: 22, fontWeight: 700, color: "var(--text)", lineHeight: 1.2 }}>
                {item.value}
              </div>
              {item.trend && item.trend.length > 1 && (
                <MiniSparkline
                  values={item.trend}
                  width={76}
                  height={22}
                  color={item.tone && item.tone !== "neutral" ? accent : "var(--brand)"}
                />
              )}
            </div>
            {item.sublabel && (
              <div style={{ fontSize: 12, color: "var(--muted)" }}>{item.sublabel}</div>
            )}
          </div>
        );
        if (item.to) {
          return (
            <Link key={item.label} to={item.to} style={{ textDecoration: "none", color: "inherit", display: "block" }}>
              {content}
            </Link>
          );
        }
        return <div key={item.label}>{content}</div>;
      })}
    </div>
  );
}

/** The KPI frames while the first answer is on its way, so the page does not jump when it lands. */
export function KpiStripSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div data-testid="kpi-skeleton" aria-busy="true" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(185px, 1fr))", gap: 10 }}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="kpi-card" style={{ borderTop: "3px solid var(--line)", display: "flex", flexDirection: "column", gap: 8 }}>
          <Skeleton width="60%" height={11} />
          <Skeleton width={70} height={24} />
          <Skeleton width="80%" height={11} />
        </div>
      ))}
    </div>
  );
}
