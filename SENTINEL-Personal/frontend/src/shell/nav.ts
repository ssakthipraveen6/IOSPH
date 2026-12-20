export interface NavItem {
  id: string;
  label: string;
  phase: 1 | 2 | 3;
  minRole?: "admin" | "manager" | "operator" | "viewer";
}

export interface NavGroup {
  group: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    group: "Overview",
    items: [
      { id: "home", label: "Home", phase: 1 },
      { id: "estate", label: "Estate map", phase: 2 },
    ],
  },
  {
    group: "Respond",
    items: [
      { id: "problems", label: "Problems", phase: 2 },
      { id: "correlation", label: "Correlation by app", phase: 2 },
      { id: "alerts", label: "Alerts & on-call", phase: 2 },
      { id: "actions", label: "Actions & approvals", phase: 2 },
    ],
  },
  {
    group: "Observe",
    items: [
      { id: "infrastructure", label: "Infrastructure", phase: 1 },
      { id: "apps", label: "Applications", phase: 1 },
      { id: "hosts", label: "Hosts", phase: 1 },
      { id: "databases", label: "Databases", phase: 1 },
      { id: "kubernetes", label: "Kubernetes", phase: 2 },
      { id: "network-edge", label: "Network edge (Avi)", phase: 2 },
      { id: "storage", label: "Storage (NAS)", phase: 2 },
      { id: "health-checks", label: "Health checks", phase: 1 },
    ],
  },
  {
    group: "Investigate",
    items: [
      { id: "logs", label: "Logs", phase: 1 },
      { id: "anomalies", label: "Anomalies", phase: 2 },
      { id: "tracing", label: "Tracing", phase: 2 },
      { id: "metrics", label: "Metrics & dashboards", phase: 2 },
    ],
  },
  {
    group: "Plan & prevent",
    items: [
      { id: "changes", label: "Changes & maintenance", phase: 2 },
      { id: "capacity", label: "Capacity & runway", phase: 3 },
      { id: "licences", label: "Certificates & licences", phase: 2 },
      { id: "versions", label: "Versions & drift", phase: 2 },
      { id: "security", label: "Security & posture", phase: 2 },
    ],
  },
  {
    group: "Report",
    items: [
      { id: "management", label: "Management summary", phase: 3 },
      { id: "leadership", label: "Leadership", phase: 3 },
      { id: "reports", label: "Reports & exports", phase: 3 },
    ],
  },
  {
    group: "Administer",
    items: [
      { id: "alert-rules", label: "Alert rules", phase: 1, minRole: "admin" },
      { id: "inventory", label: "Inventory", phase: 1, minRole: "admin" },
      { id: "collectors", label: "Collectors & agents", phase: 1, minRole: "admin" },
      { id: "readiness", label: "Data readiness", phase: 1 },
      { id: "platform-health", label: "Platform health", phase: 1 },
      { id: "access-audit", label: "Access & audit", phase: 1 },
      { id: "settings", label: "Settings", phase: 1, minRole: "admin" },
    ],
  },
];

export const ALL_NAV_IDS = new Set([
  ...NAV.flatMap((g) => g.items.map((i) => i.id)),
  // Legacy / redirected IDs kept routable so bookmarks and old off-switches work
  "favorites",
  "console-overview",
  "status",
  "impact",
  "dependencies",
  "incidents",
  "issues",
  "fix-actions",
  "approvals",
  "catalog",
  "infra-health",
  "services",
  "traces",
  "dashboards",
  "scorecard",
  "slos",
  "excel-dashboards",
  "features",
  "ask",
  "avi-nas",
  "maintenance",
]);
