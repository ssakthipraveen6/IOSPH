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
      { id: "favorites", label: "Favorites", phase: 1 },
      { id: "home", label: "Home", phase: 1 },
      { id: "console-overview", label: "Console overview", phase: 1 },
      { id: "status", label: "Status page", phase: 3 },
      { id: "impact", label: "Impact map", phase: 2 },
      { id: "dependencies", label: "Dependencies", phase: 2 },
    ],
  },
  {
    group: "Respond",
    items: [
      { id: "problems", label: "Problems", phase: 2 },
      { id: "correlation", label: "Correlation", phase: 2 },
      { id: "alerts", label: "Alerts & on-call", phase: 2 },
      { id: "approvals", label: "Approvals", phase: 2 },
      { id: "fix-actions", label: "Fix actions", phase: 2 },
      { id: "incidents", label: "Incidents", phase: 3 },
      { id: "issues", label: "Open issues", phase: 2 },
      { id: "ask", label: "Ask SENTINEL", phase: 3 },
    ],
  },
  {
    group: "Observe",
    items: [
      { id: "infra-health", label: "Infra health", phase: 1 },
      { id: "catalog", label: "All apps & components", phase: 1 },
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
      { id: "services", label: "Services", phase: 2 },
      { id: "traces", label: "Traces", phase: 2 },
      { id: "metrics", label: "Metrics explorer", phase: 2 },
      { id: "dashboards", label: "Dashboards", phase: 3 },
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
      { id: "scorecard", label: "Scorecard", phase: 3 },
      { id: "excel-dashboards", label: "App dashboards", phase: 3 },
      { id: "slos", label: "SLOs", phase: 3 },
      { id: "reports", label: "Scheduled reports", phase: 3 },
    ],
  },
  {
    group: "Administer",
    items: [
      { id: "alert-rules", label: "Alert rules", phase: 1, minRole: "admin" },
      { id: "inventory", label: "Inventory", phase: 1, minRole: "admin" },
      { id: "features", label: "Features", phase: 1, minRole: "admin" },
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
  "avi-nas",
  "maintenance",
]);
