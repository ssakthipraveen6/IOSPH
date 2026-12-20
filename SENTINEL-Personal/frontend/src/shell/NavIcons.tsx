import type { ReactNode } from "react";

const ICON_PATHS: Record<string, ReactNode> = {
  favorites: (
    <path d="M8 2.2l1.8 3.7 4.1.6-3 2.9.7 4.1L8 11.6l-3.6 1.9.7-4.1-3-2.9 4.1-.6L8 2.2z" />
  ),
  home: (
    <>
      <path d="M3 9.5L8 4l5 5.5" />
      <path d="M4.5 8.5V13.5h7V8.5" />
    </>
  ),
  estate: (
    <>
      <circle cx="4" cy="4" r="1.5" />
      <circle cx="12" cy="4" r="1.5" />
      <circle cx="8" cy="12" r="1.5" />
      <path d="M5.2 5.1L7 10.6M10.8 5.1L9 10.6M5.5 4h5" />
    </>
  ),
  actions: (
    <>
      <path d="M8 2l5 2v4c0 3.2-2.1 5.3-5 6-2.9-.7-5-2.8-5-6V4l5-2z" />
      <path d="M5.8 8.2L7.3 9.7l3-3.2" />
    </>
  ),
  infrastructure: (
    <>
      <rect x="2.5" y="2.5" width="11" height="4" rx="1" />
      <rect x="2.5" y="9.5" width="11" height="4" rx="1" />
      <path d="M5 4.5h1M5 11.5h1" />
    </>
  ),
  tracing: (
    <>
      <path d="M4 6h10M7 12h10M10 18h10" />
    </>
  ),
  impact: (
    <>
      <circle cx="4" cy="4" r="1.5" />
      <circle cx="12" cy="4" r="1.5" />
      <circle cx="8" cy="12" r="1.5" />
      <path d="M5.2 5.1L7 10.6M10.8 5.1L9 10.6M5.5 4h5" />
    </>
  ),
  readiness: (
    <>
      <path d="M2 8h3l2-4 2 8 2-4h3" />
    </>
  ),
  services: (
    <>
      <circle cx="6" cy="6" r="2.5" /><circle cx="18" cy="6" r="2.5" /><circle cx="12" cy="18" r="2.5" /><path d="M8 7.5l3 8M16 7.5l-3 8M8.5 6h7" />
    </>
  ),
  traces: (
    <>
      <path d="M4 6h10M7 12h10M10 18h10" />
    </>
  ),
  issues: (
    <>
      <circle cx="8" cy="8" r="6" />
      <path d="M8 4.8v3.8M8 10.9v.4" />
    </>
  ),
  correlation: (
    <>
      <rect x="2" y="2.5" width="4" height="3" rx="0.6" />
      <rect x="10" y="2.5" width="4" height="3" rx="0.6" />
      <rect x="6" y="10.5" width="4" height="3" rx="0.6" />
      <path d="M4 5.5v2.5h8V5.5M8 8v2.5" />
    </>
  ),
  problems: (
    <>
      <path d="M8 2.5L14 13H2L8 2.5z" />
      <path d="M8 6.5v3M8 11.2v.3" />
    </>
  ),
  alerts: (
    <>
      <path d="M4.5 7a3.5 3.5 0 017 0c0 2.5 1 3.5 1.5 4H3c.5-.5 1.5-1.5 1.5-4z" />
      <path d="M6.8 12.5a1.3 1.3 0 002.4 0" />
    </>
  ),
  approvals: (
    <>
      <path d="M8 2l5 2v4c0 3.2-2.1 5.3-5 6-2.9-.7-5-2.8-5-6V4l5-2z" />
      <path d="M5.8 8.2L7.3 9.7l3-3.2" />
    </>
  ),
  "fix-actions": (
    <path d="M9 2L4.5 9H8l-1 5 4.5-7H8L9 2z" />
  ),
  incidents: (
    <>
      <rect x="2.5" y="3.5" width="11" height="9" rx="1.5" />
      <path d="M6 7h4M6 9.5h2.5" />
    </>
  ),
  ask: (
    <>
      <path d="M3 4.5A1.5 1.5 0 014.5 3h7A1.5 1.5 0 0113 4.5v5a1.5 1.5 0 01-1.5 1.5H6.5L3.5 13.5V11A1.5 1.5 0 013 9.5v-5z" />
      <path d="M6 6.5h4M6 8.5h2.5" />
    </>
  ),
  apps: (
    <>
      <rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1" />
      <rect x="9" y="2.5" width="4.5" height="4.5" rx="1" />
      <rect x="2.5" y="9" width="4.5" height="4.5" rx="1" />
      <rect x="9" y="9" width="4.5" height="4.5" rx="1" />
    </>
  ),
  hosts: (
    <>
      <rect x="2.5" y="3" width="11" height="4" rx="1" />
      <rect x="2.5" y="9" width="11" height="4" rx="1" />
      <path d="M5 5h.5M5 11h.5" />
    </>
  ),
  databases: (
    <>
      <ellipse cx="8" cy="4.2" rx="5" ry="1.7" />
      <path d="M3 4.2v7.6c0 .9 2.2 1.7 5 1.7s5-.8 5-1.7V4.2" />
      <path d="M3 8c0 .9 2.2 1.7 5 1.7s5-.8 5-1.7" />
    </>
  ),
  kubernetes: (
    <>
      <path d="M8 2.2l5 2.9v5.8L8 13.8l-5-2.9V5.1L8 2.2z" />
      <circle cx="8" cy="8" r="1.8" />
    </>
  ),
  "network-edge": (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M2.5 8h11M8 2.5c1.7 1.6 2.5 3.4 2.5 5.5S9.7 11.9 8 13.5C6.3 11.9 5.5 10.1 5.5 8S6.3 4.1 8 2.5z" />
    </>
  ),
  storage: (
    <>
      <rect x="2.5" y="4" width="11" height="8" rx="1.5" />
      <path d="M2.5 9h11M10.5 10.5h1" />
    </>
  ),
  "health-checks": (
    <path d="M2 8h2.5l1.5-3.5 2.5 7 1.5-3.5H14" />
  ),
  logs: (
    <>
      <rect x="2.5" y="3" width="11" height="10" rx="1.5" />
      <path d="M5 6.5L7 8 5 9.5M8.5 9.5H11" />
    </>
  ),
  metrics: (
    <>
      <path d="M2.5 12.5h11M3.5 10.5l3-3 2.5 2 3.5-4.5" />
    </>
  ),
  dashboards: (
    <>
      <rect x="2.5" y="2.5" width="4.5" height="6" rx="1" />
      <rect x="9" y="2.5" width="4.5" height="4" rx="1" />
      <rect x="9" y="8.5" width="4.5" height="5" rx="1" />
      <rect x="2.5" y="10.5" width="4.5" height="3" rx="1" />
    </>
  ),
  changes: (
    <>
      <circle cx="8" cy="8" r="2" />
      <path d="M2.5 8H6M10 8h3.5" />
    </>
  ),
  maintenance: (
    <>
      <rect x="2.5" y="3.5" width="11" height="10" rx="1.5" />
      <path d="M2.5 6.5h11M5.5 2v2.5M10.5 2v2.5M8 8.5v2l1.5 1" />
    </>
  ),
  capacity: (
    <>
      <path d="M3 11.5a5.5 5.5 0 1110 0" />
      <path d="M8 9.5l2.8-2.8" />
    </>
  ),
  licences: (
    <>
      <circle cx="5.5" cy="8" r="2.5" />
      <path d="M8 8h5.5M11.5 8v2.2M13.5 8v1.6" />
    </>
  ),
  versions: (
    <>
      <path d="M3 3h5l5 5-5 5-5-5V3z" />
      <circle cx="5.5" cy="5.5" r=".7" />
    </>
  ),
  security: (
    <>
      <path d="M8 2l5 2v4c0 3.2-2.1 5.3-5 6-2.9-.7-5-2.8-5-6V4l5-2z" />
      <path d="M8 5.5v3M8 10.3v.3" />
    </>
  ),
  management: (
    <>
      <rect x="2.5" y="5" width="11" height="8" rx="1.5" />
      <path d="M6 5V3.5h4V5M2.5 8.5h11" />
    </>
  ),
  leadership: (
    <>
      <path d="M2.5 13.5h11M4 13.5V9M8 13.5V5M12 13.5V7" />
      <path d="M3 6.5l4-3 3 2 3.5-3" />
    </>
  ),
  "excel-dashboards": (
    <>
      <path d="M3 13V9M6.5 13V6M10 13V8M13.5 13V4" />
    </>
  ),
  slos: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <circle cx="8" cy="8" r="2.8" />
      <circle cx="8" cy="8" r=".7" />
    </>
  ),
  reports: (
    <>
      <path d="M4 2.5h5.5L12.5 5.5V13.5H4V2.5z" />
      <path d="M9.5 2.5v3h3M6 8.5h4M6 10.8h4" />
    </>
  ),
  status: (
    <>
      <circle cx="8" cy="8" r="1.5" />
      <path d="M4.8 4.8a4.5 4.5 0 000 6.4M11.2 4.8a4.5 4.5 0 010 6.4" />
    </>
  ),
  "alert-rules": (
    <>
      <path d="M3 4.5h10M3 8h10M3 11.5h10" />
      <circle cx="6" cy="4.5" r="1.2" />
      <circle cx="10.5" cy="8" r="1.2" />
      <circle cx="5" cy="11.5" r="1.2" />
    </>
  ),
  inventory: (
    <>
      <path d="M2.5 4h4l1.2 1.5h5.8v7h-11V4z" />
    </>
  ),
  features: (
    <>
      <rect x="2.5" y="5" width="11" height="6" rx="3" />
      <circle cx="10.2" cy="8" r="1.6" />
    </>
  ),
  collectors: (
    <>
      <rect x="4.5" y="4.5" width="7" height="7" rx="1" />
      <path d="M6.5 2.5v2M9.5 2.5v2M6.5 11.5v2M9.5 11.5v2M2.5 6.5h2M2.5 9.5h2M11.5 6.5h2M11.5 9.5h2" />
    </>
  ),
  "platform-health": (
    <>
      <path d="M8 13s-5-3.1-5-6.6A2.9 2.9 0 018 4.5a2.9 2.9 0 015 1.9C13 9.9 8 13 8 13z" />
    </>
  ),
  "access-audit": (
    <>
      <rect x="3.5" y="7" width="9" height="6" rx="1.2" />
      <path d="M5.5 7V5.2a2.5 2.5 0 015 0V7" />
    </>
  ),
  settings: (
    <>
      <circle cx="8" cy="8" r="2.2" />
      <path d="M8 2.2v1.5M8 12.3v1.5M2.2 8h1.5M12.3 8h1.5M3.9 3.9l1.1 1.1M11 11l1.1 1.1M12.1 3.9L11 5M5 11l-1.1 1.1" />
    </>
  ),
  demo: (
    <>
      <circle cx="8" cy="8" r="5.5" />
      <path d="M6.5 5.5l4 2.5-4 2.5v-5z" />
    </>
  ),
};

/** Compact 16x16 stroke icon for each sidebar navigation item. */
export function NavIcon({ id }: { id: string }) {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ flexShrink: 0 }}
    >
      {ICON_PATHS[id] ?? <circle cx="8" cy="8" r="4" />}
    </svg>
  );
}
