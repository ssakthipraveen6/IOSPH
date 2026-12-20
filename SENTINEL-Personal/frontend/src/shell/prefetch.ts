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
  estate: {
    chunk: () => import("../views/estate/EstateView").then((m) => ({ default: m.EstateView })),
    paths: ["/api/estate/graph", "/api/risks"],
  },
  infrastructure: {
    chunk: () => import("../views/infra/InfraHealthView").then((m) => ({ default: m.InfraHealthView })),
    paths: ["/api/infra/overview"],
  },
  home: {
    chunk: () => import("../views/home/HomeView").then((m) => ({ default: m.HomeView })),
    paths: ["/api/health", "/api/estate", "/api/topology"],
  },
  readiness: {
    chunk: () => import("../views/readiness/ReadinessView").then((m) => ({ default: m.ReadinessView })),
    paths: ["/api/readiness"],
  },
  tracing: {
    chunk: () => import("../views/traces/TracingView").then((m) => ({ default: m.TracingView })),
    paths: ["/api/traces"],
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
  actions: {
    chunk: () => import("../views/actions/ActionsView").then((m) => ({ default: m.ActionsView })),
    paths: ["/api/approvals", "/api/actions/catalogue"],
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
  changes: {
    chunk: () => import("../views/changes/ChangesView").then((m) => ({ default: m.ChangesView })),
    paths: ["/api/changes?"],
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
  leadership: {
    chunk: () => import("../views/leadership/LeadershipView").then((m) => ({ default: m.LeadershipView })),
    paths: ["/api/leadership?days=30"],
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
    // Final Plan F1: preload all JS chunks (cheap), warm API data only for the 5 core landing views.
    const queue = ["home", "problems", "apps", "hosts", "alerts"];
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
