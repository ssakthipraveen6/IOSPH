import type { QueryClient } from "@tanstack/react-query";
import type { ComponentType } from "react";
import { apiFetch, getEnv } from "../api/client";
import { apiKey } from "../api/queryClient";
import { readApiError } from "../shared/useApi";

export interface ViewPrefetchEntry {
  chunk: () => Promise<{ default: ComponentType<object> }>;
  paths: string[];
}

export const VIEW_PREFETCH: Record<string, ViewPrefetchEntry> = {
  favorites: {
    chunk: () => import("../views/favorites/FavoritesView").then((m) => ({ default: m.FavoritesView })),
    paths: [],
  },
  "infra-health": {
    chunk: () => import("../views/infra/InfraHealthView").then((m) => ({ default: m.InfraHealthView })),
    paths: ["/api/infra/overview"],
  },
  catalog: {
    chunk: () => import("../views/catalog/CatalogView").then((m) => ({ default: m.CatalogView })),
    paths: ["/api/infra/catalog"],
  },
  "console-overview": {
    chunk: () => import("../views/console-overview/ConsoleOverviewView").then((m) => ({ default: m.ConsoleOverviewView })),
    paths: ["/api/infra/console-overview"],
  },
  scorecard: {
    chunk: () => import("../views/scorecard/ScorecardView").then((m) => ({ default: m.ScorecardView })),
    paths: ["/api/scorecard"],
  },
  dependencies: {
    chunk: () => import("../views/dependencies/DependenciesView").then((m) => ({ default: m.DependenciesView })),
    paths: ["/api/estate/map", "/api/risks"],
  },
  home: {
    chunk: () => import("../views/home/HomeView").then((m) => ({ default: m.HomeView })),
    paths: ["/api/health", "/api/estate", "/api/topology"],
  },
  impact: {
    chunk: () => import("../views/impact/ImpactView").then((m) => ({ default: m.ImpactView })),
    paths: ["/api/problems", "/api/topology"],
  },
  readiness: {
    chunk: () => import("../views/readiness/ReadinessView").then((m) => ({ default: m.ReadinessView })),
    paths: ["/api/readiness"],
  },
  services: {
    chunk: () => import("../views/traces/ServicesView").then((m) => ({ default: m.ServicesView })),
    paths: ["/api/services?window_min=60"],
  },
  traces: {
    chunk: () => import("../views/traces/TracesView").then((m) => ({ default: m.TracesView })),
    paths: ["/api/traces"],
  },
  issues: {
    chunk: () => import("../views/issues/IssuesView").then((m) => ({ default: m.IssuesView })),
    paths: ["/api/issues"],
  },
  correlation: {
    chunk: () => import("../views/correlation/CorrelationView").then((m) => ({ default: m.CorrelationView })),
    paths: ["/api/problems"],
  },
  problems: {
    chunk: () => import("../views/problems/ProblemsView").then((m) => ({ default: m.ProblemsView })),
    paths: ["/api/problems"],
  },
  alerts: {
    chunk: () => import("../views/alerts/AlertsView").then((m) => ({ default: m.AlertsView })),
    paths: ["/api/inbox", "/api/oncall/current"],
  },
  approvals: {
    chunk: () => import("../views/approvals/ApprovalsView").then((m) => ({ default: m.ApprovalsView })),
    paths: ["/api/approvals"],
  },
  "fix-actions": {
    chunk: () => import("../views/fix-actions/FixActionsView").then((m) => ({ default: m.FixActionsView })),
    paths: ["/api/actions/catalogue", "/api/approvals"],
  },
  incidents: {
    chunk: () => import("../views/incidents/IncidentsView").then((m) => ({ default: m.IncidentsView })),
    paths: ["/api/history"],
  },
  ask: {
    chunk: () => import("../views/ask/AskView").then((m) => ({ default: m.AskView })),
    paths: [],
  },
  apps: {
    chunk: () => import("../views/apps/AppsList").then((m) => ({ default: m.AppsList })),
    paths: ["/api/apps"],
  },
  hosts: {
    chunk: () => import("../views/hosts/HostsList").then((m) => ({ default: m.HostsList })),
    paths: ["/api/hosts"],
  },
  databases: {
    chunk: () => import("../views/databases/DatabasesView").then((m) => ({ default: m.DatabasesView })),
    paths: ["/api/databases"],
  },
  kubernetes: {
    chunk: () => import("../views/kubernetes/KubernetesView").then((m) => ({ default: m.KubernetesView })),
    paths: ["/api/kubernetes"],
  },
  "network-edge": {
    chunk: () => import("../views/network-edge/NetworkEdgeView").then((m) => ({ default: m.NetworkEdgeView })),
    paths: ["/api/avi-nas"],
  },
  storage: {
    chunk: () => import("../views/storage/StorageView").then((m) => ({ default: m.StorageView })),
    paths: ["/api/avi-nas"],
  },
  "avi-nas": {
    chunk: () => import("../views/network-edge/NetworkEdgeView").then((m) => ({ default: m.NetworkEdgeView })),
    paths: ["/api/avi-nas"],
  },
  "health-checks": {
    chunk: () => import("../views/health-checks/HealthChecksView").then((m) => ({ default: m.HealthChecksView })),
    paths: ["/api/checks"],
  },
  logs: {
    chunk: () => import("../views/logs/LogsView").then((m) => ({ default: m.LogsView })),
    paths: ["/api/logs?", "/api/logs/facets?", "/api/logs/volume?"],
  },
  anomalies: {
    chunk: () => import("../views/anomalies/AnomaliesView").then((m) => ({ default: m.AnomaliesView })),
    paths: ["/api/anomalies?status=open"],
  },
  metrics: {
    chunk: () => import("../views/metrics/MetricsView").then((m) => ({ default: m.MetricsView })),
    paths: ["/api/metrics/names?prefix="],
  },
  dashboards: {
    chunk: () => import("../views/dashboards/DashboardsView").then((m) => ({ default: m.DashboardsView })),
    paths: ["/api/dashboards"],
  },
  changes: {
    chunk: () => import("../views/changes/ChangesView").then((m) => ({ default: m.ChangesView })),
    paths: ["/api/changes?"],
  },
  maintenance: {
    chunk: () => import("../views/maintenance/MaintenanceView").then((m) => ({ default: m.MaintenanceView })),
    paths: ["/api/maintenance"],
  },
  capacity: {
    chunk: () => import("../views/capacity/CapacityView").then((m) => ({ default: m.CapacityView })),
    paths: ["/api/capacity?horizon_days=30"],
  },
  licences: {
    chunk: () => import("../views/licences/LicencesView").then((m) => ({ default: m.LicencesView })),
    paths: ["/api/licences"],
  },
  versions: {
    chunk: () => import("../views/versions/VersionsView").then((m) => ({ default: m.VersionsView })),
    paths: ["/api/versions"],
  },
  security: {
    chunk: () => import("../views/security/SecurityView").then((m) => ({ default: m.SecurityView })),
    paths: ["/api/security"],
  },
  management: {
    chunk: () => import("../views/management/ManagementView").then((m) => ({ default: m.ManagementView })),
    paths: ["/api/management?days=30"],
  },
  "excel-dashboards": {
    chunk: () => import("../views/excel-dashboards/ExcelDashboardsView").then((m) => ({ default: m.ExcelDashboardsView })),
    paths: ["/api/excel-dashboards"],
  },
  slos: {
    chunk: () => import("../views/slos/SlosView").then((m) => ({ default: m.SlosView })),
    paths: ["/api/slos"],
  },
  reports: {
    chunk: () => import("../views/reports/ReportsView").then((m) => ({ default: m.ReportsView })),
    paths: ["/api/reports"],
  },
  status: {
    chunk: () => import("../views/status/StatusView").then((m) => ({ default: m.StatusView })),
    paths: ["/api/status"],
  },
  "alert-rules": {
    chunk: () => import("../views/alert-rules/AlertRulesView").then((m) => ({ default: m.AlertRulesView })),
    paths: ["/api/alerts/rules"],
  },
  inventory: {
    chunk: () => import("../views/inventory/InventoryView").then((m) => ({ default: m.InventoryView })),
    paths: ["/api/inventory/files"],
  },
  features: {
    chunk: () => import("../views/settings/FeaturesView").then((m) => ({ default: m.FeaturesView })),
    paths: ["/api/switches"],
  },
  collectors: {
    chunk: () => import("../views/collectors/CollectorsView").then((m) => ({ default: m.CollectorsView })),
    paths: ["/api/fleet?"],
  },
  "platform-health": {
    chunk: () => import("../views/platform-health/PlatformHealthView").then((m) => ({ default: m.PlatformHealthView })),
    paths: ["/api/platform"],
  },
  "access-audit": {
    chunk: () => import("../views/access-audit/AccessAuditView").then((m) => ({ default: m.AccessAuditView })),
    paths: ["/api/audit"],
  },
  settings: {
    chunk: () => import("../views/settings/SettingsView").then((m) => ({ default: m.SettingsView })),
    paths: ["/api/settings"],
  },
};

export function prefetchView(id: string, qc: QueryClient): void {
  const entry = VIEW_PREFETCH[id];
  if (!entry) return;
  void entry.chunk().catch(() => {});
  const env = getEnv();
  for (const path of entry.paths) {
    void qc.prefetchQuery({
      queryKey: apiKey(path, env),
      queryFn: async ({ signal }) => {
        const resp = await apiFetch(path, { signal });
        if (!resp.ok) throw new Error(await readApiError(resp));
        return resp.json();
      },
    });
  }
}

let _hoverTimer: ReturnType<typeof setTimeout> | null = null;

export function schedulePrefetchView(id: string, qc: QueryClient): void {
  if (_hoverTimer !== null) clearTimeout(_hoverTimer);
  _hoverTimer = setTimeout(() => {
    _hoverTimer = null;
    prefetchView(id, qc);
  }, 80);
}

export function preloadAllChunks(qc: QueryClient): void {
  const run = async () => {
    for (const entry of Object.values(VIEW_PREFETCH)) {
      void entry.chunk().catch(() => {});
    }
    const priority = ["home", "console-overview", "infra-health", "catalog", "apps", "hosts", "problems", "scorecard"];
    // Skip views whose endpoints return 503 when optional stores (VictoriaMetrics / ClickHouse) are unconfigured.
    const skipPrefetch = new Set(["services", "traces"]);
    const rest = Object.keys(VIEW_PREFETCH).filter((id) => !priority.includes(id) && !skipPrefetch.has(id));
    const queue = [...priority, ...rest];
    // Let the active route's own queries settle before warming background routes.
    await new Promise((r) => setTimeout(r, 1500));
    const concurrency = 2;
    let idx = 0;
    async function worker() {
      while (idx < queue.length) {
        const id = queue[idx++];
        prefetchView(id, qc);
        await new Promise((r) => setTimeout(r, 120));
      }
    }
    await Promise.all(Array.from({ length: concurrency }, () => worker()));
  };
  if (typeof window !== "undefined" && "requestIdleCallback" in window) {
    (window as Window & { requestIdleCallback: (cb: () => void) => void }).requestIdleCallback(() => void run());
  } else {
    setTimeout(() => void run(), 1500);
  }
}
