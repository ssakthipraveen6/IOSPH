import { lazy, Suspense } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import { keepQuery } from "./shared/keepQuery";
import { AuthGate } from "./auth/AuthGate";
import { Layout } from "./shell/Layout";
import { ScopeProvider } from "./shell/ScopeContext";
import { ALL_NAV_IDS } from "./shell/nav";
import { RouteSkeleton } from "./shell/RouteSkeleton";
import { useBootstrap } from "./shell/useBootstrap";
import { formatTime } from "./shared/time";

// Each view is loaded on first use, so the login page and Home load faster.
const ActionsView = lazy(() => import("./views/actions/ActionsView").then((m) => ({ default: m.ActionsView })));
const AlertRulesView = lazy(() => import("./views/alert-rules/AlertRulesView").then((m) => ({ default: m.AlertRulesView })));
const AlertsView = lazy(() => import("./views/alerts/AlertsView").then((m) => ({ default: m.AlertsView })));
const AccessAuditView = lazy(() => import("./views/access-audit/AccessAuditView").then((m) => ({ default: m.AccessAuditView })));
const AppPage = lazy(() => import("./views/apps/AppPage").then((m) => ({ default: m.AppPage })));
const AppsList = lazy(() => import("./views/apps/AppsList").then((m) => ({ default: m.AppsList })));
const NetworkEdgeView = lazy(() => import("./views/network-edge/NetworkEdgeView").then((m) => ({ default: m.NetworkEdgeView })));
const StorageView = lazy(() => import("./views/storage/StorageView").then((m) => ({ default: m.StorageView })));
const CapacityView = lazy(() => import("./views/capacity/CapacityView").then((m) => ({ default: m.CapacityView })));
const ChangesView = lazy(() => import("./views/changes/ChangesView").then((m) => ({ default: m.ChangesView })));
const CollectorsView = lazy(() => import("./views/collectors/CollectorsView").then((m) => ({ default: m.CollectorsView })));
const DashboardPage = lazy(() => import("./views/dashboards/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const DatabasePage = lazy(() => import("./views/databases/DatabasePage").then((m) => ({ default: m.DatabasePage })));
const DatabasesView = lazy(() => import("./views/databases/DatabasesView").then((m) => ({ default: m.DatabasesView })));
const HealthChecksView = lazy(() => import("./views/health-checks/HealthChecksView").then((m) => ({ default: m.HealthChecksView })));
const HomeView = lazy(() => import("./views/home/HomeView").then((m) => ({ default: m.HomeView })));
const HostPage = lazy(() => import("./views/hosts/HostPage").then((m) => ({ default: m.HostPage })));
const HostsList = lazy(() => import("./views/hosts/HostsList").then((m) => ({ default: m.HostsList })));
const EstateView = lazy(() => import("./views/estate/EstateView").then((m) => ({ default: m.EstateView })));
const InfraHealthView = lazy(() => import("./views/infra/InfraHealthView").then((m) => ({ default: m.InfraHealthView })));
const ReadinessView = lazy(() => import("./views/readiness/ReadinessView").then((m) => ({ default: m.ReadinessView })));
const TracingView = lazy(() => import("./views/traces/TracingView").then((m) => ({ default: m.TracingView })));
const CorrelationByAppView = lazy(() => import("./views/correlation/CorrelationByAppView").then((m) => ({ default: m.CorrelationByAppView })));
const InventoryView = lazy(() => import("./views/inventory/InventoryView").then((m) => ({ default: m.InventoryView })));
const ClusterPage = lazy(() => import("./views/kubernetes/ClusterPage").then((m) => ({ default: m.ClusterPage })));
const KubernetesView = lazy(() => import("./views/kubernetes/KubernetesView").then((m) => ({ default: m.KubernetesView })));
const NamespacePage = lazy(() => import("./views/kubernetes/NamespacePage").then((m) => ({ default: m.NamespacePage })));
const WorkloadPage = lazy(() => import("./views/kubernetes/WorkloadPage").then((m) => ({ default: m.WorkloadPage })));
const LicencesView = lazy(() => import("./views/licences/LicencesView").then((m) => ({ default: m.LicencesView })));
const LogsView = lazy(() => import("./views/logs/LogsView").then((m) => ({ default: m.LogsView })));
const ManagementHubView = lazy(() => import("./views/management/ManagementHubView").then((m) => ({ default: m.ManagementHubView })));
const LeadershipView = lazy(() => import("./views/leadership/LeadershipView").then((m) => ({ default: m.LeadershipView })));
const MetricsHubView = lazy(() => import("./views/metrics/MetricsHubView").then((m) => ({ default: m.MetricsHubView })));
const AnomaliesView = lazy(() => import("./views/anomalies/AnomaliesView").then((m) => ({ default: m.AnomaliesView })));
const PlatformHealthView = lazy(() => import("./views/platform-health/PlatformHealthView").then((m) => ({ default: m.PlatformHealthView })));
const ProblemsView = lazy(() => import("./views/problems/ProblemsView").then((m) => ({ default: m.ProblemsView })));
const ReportsHubView = lazy(() => import("./views/reports/ReportsHubView").then((m) => ({ default: m.ReportsHubView })));
const SecurityView = lazy(() => import("./views/security/SecurityView").then((m) => ({ default: m.SecurityView })));
const SettingsHubView = lazy(() => import("./views/settings/SettingsHubView").then((m) => ({ default: m.SettingsHubView })));
const StatusView = lazy(() => import("./views/status/StatusView").then((m) => ({ default: m.StatusView })));
const VersionsView = lazy(() => import("./views/versions/VersionsView").then((m) => ({ default: m.VersionsView })));

function ViewRouter() {
  const { view } = useParams<{ view: string }>();
  const location = useLocation();
  const boot = useBootstrap();
  const viewsOff = boot.data?.views_off_detail ?? {};
  const userRole = boot.data?.user?.role;

  if (!view || !ALL_NAV_IDS.has(view)) {
    return <Navigate to="/home" replace />;
  }
  if (viewsOff[view]) {
    const info = viewsOff[view];
    return (
      <div style={{ padding: 20, border: "1px solid var(--line)", borderRadius: 6, background: "var(--panel)" }}>
        <p style={{ margin: 0, fontSize: 14 }}>
          This view is switched off by {info.by ?? "admin"}
          {info.at ? ` on ${formatTime(info.at, "full")}` : ""}: {info.reason ?? "No reason given"}
        </p>
        {userRole === "admin" && (
          <p style={{ marginTop: 10, fontSize: 13 }}>
            <Link to="/settings?tab=features" style={{ color: "var(--brand)" }}>Manage in Features</Link>
          </p>
        )}
      </div>
    );
  }
  // Legacy redirects (Step 1.2)
  if (view === "favorites" || view === "console-overview") {
    return <Navigate to={keepQuery("/home", location.search)} replace />;
  }
  if (view === "impact") {
    return <Navigate to={keepQuery("/problems?view=map", location.search)} replace />;
  }
  if (view === "dependencies") {
    return <Navigate to={keepQuery("/estate", location.search)} replace />;
  }
  if (view === "incidents") {
    return <Navigate to={keepQuery("/problems?tab=history", location.search)} replace />;
  }
  if (view === "issues") {
    return <Navigate to={keepQuery("/problems?tab=known", location.search)} replace />;
  }
  if (view === "fix-actions") {
    return <Navigate to={keepQuery("/actions?tab=catalogue", location.search)} replace />;
  }
  if (view === "approvals") {
    return <Navigate to={keepQuery("/actions?tab=pending", location.search)} replace />;
  }
  if (view === "catalog") {
    return <Navigate to={keepQuery("/apps?show=components", location.search)} replace />;
  }
  if (view === "infra-health") {
    return <Navigate to={keepQuery("/infrastructure", location.search)} replace />;
  }
  if (view === "services") {
    return <Navigate to={keepQuery("/tracing?tab=services", location.search)} replace />;
  }
  if (view === "traces") {
    return <Navigate to={keepQuery("/tracing", location.search)} replace />;
  }
  if (view === "dashboards") {
    return <Navigate to={keepQuery("/metrics?tab=dashboards", location.search)} replace />;
  }
  if (view === "scorecard") {
    return <Navigate to={keepQuery("/management?tab=scorecard", location.search)} replace />;
  }
  if (view === "slos") {
    return <Navigate to={keepQuery("/management?tab=slos", location.search)} replace />;
  }
  if (view === "excel-dashboards") {
    return <Navigate to={keepQuery("/reports?tab=excel", location.search)} replace />;
  }
  if (view === "features") {
    return <Navigate to={keepQuery("/settings?tab=features", location.search)} replace />;
  }
  if (view === "ask") {
    return <Navigate to={keepQuery("/home?ask=1", location.search)} replace />;
  }
  if (view === "home") {
    return <HomeView />;
  }
  if (view === "estate") {
    return <EstateView />;
  }
  if (view === "apps") {
    return <AppsList />;
  }
  if (view === "hosts") {
    return <HostsList />;
  }
  if (view === "infrastructure") {
    return <InfraHealthView />;
  }
  if (view === "databases") {
    return <DatabasesView />;
  }
  if (view === "health-checks") {
    return <HealthChecksView />;
  }
  if (view === "logs") {
    return <LogsView />;
  }
  const adminOnlyViews = new Set(["settings", "inventory", "collectors", "alert-rules"]);
  if (adminOnlyViews.has(view) && userRole && userRole !== "admin") {
    return (
      <div
        role="alert"
        style={{ padding: 20, border: "1px solid var(--crit)", borderRadius: 6, background: "var(--panel)" }}
      >
        <p style={{ margin: 0, fontSize: 14, fontWeight: 600, color: "var(--crit)" }}>
          Admin access required
        </p>
        <p style={{ margin: "6px 0 0", fontSize: 13, color: "var(--muted)" }}>
          Only administrators can access this view.
        </p>
      </div>
    );
  }
  if (view === "alert-rules") {
    return <AlertRulesView />;
  }
  if (view === "maintenance") {
    return <Navigate to="/changes?tab=maintenance" replace />;
  }
  if (view === "collectors") {
    return <CollectorsView />;
  }
  if (view === "platform-health") {
    return <PlatformHealthView />;
  }
  if (view === "inventory") {
    return <InventoryView />;
  }
  if (view === "settings") {
    return <SettingsHubView />;
  }
  if (view === "security") {
    return <SecurityView />;
  }
  if (view === "changes") {
    return <ChangesView />;
  }
  if (view === "actions") {
    return <ActionsView />;
  }
  if (view === "problems") {
    return <ProblemsView />;
  }
  if (view === "readiness") {
    return <ReadinessView />;
  }
  if (view === "tracing") {
    return <TracingView />;
  }
  if (view === "correlation") {
    // Old "Correlation > At risk" links: the At risk list now lives on Problems (full-width map).
    if (new URLSearchParams(location.search).get("tab") === "risks") {
      return <Navigate to="/problems?view=map&tab=risks" replace />;
    }
    return <CorrelationByAppView />;
  }
  if (view === "alerts") {
    return <AlertsView />;
  }
  if (view === "versions") {
    return <VersionsView />;
  }
  if (view === "licences") {
    return <LicencesView />;
  }
  if (view === "kubernetes") {
    return <KubernetesView />;
  }
  if (view === "avi-nas") {
    return <Navigate to="/network-edge" replace />;
  }
  if (view === "network-edge") {
    return <NetworkEdgeView />;
  }
  if (view === "storage") {
    return <StorageView />;
  }
  if (view === "access-audit") {
    return <AccessAuditView />;
  }
  if (view === "metrics") {
    return <MetricsHubView />;
  }
  if (view === "anomalies") {
    return <AnomaliesView />;
  }
  if (view === "management") {
    return <ManagementHubView />;
  }
  if (view === "leadership") {
    return <LeadershipView />;
  }
  if (view === "capacity") {
    return <CapacityView />;
  }
  if (view === "reports") {
    return <ReportsHubView />;
  }
  if (view === "status") {
    return <StatusView />;
  }
  return <div style={{ color: "var(--muted)" }}>View: {view}</div>;
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthGate>
        {({ user, signOut }) => (
          <ScopeProvider>
          <Layout user={user} onSignOut={signOut}>
            <Suspense fallback={<RouteSkeleton />}>
            <Routes>
              <Route path="/" element={<Navigate to="/home" replace />} />
              <Route path="/compliance" element={<Navigate to="/security?tab=posture" replace />} />
              <Route path="/apps/:app" element={<AppPage />} />
              <Route path="/apps/:app/:comp" element={<AppPage />} />
              <Route path="/hosts/:host" element={<HostPage />} />
              <Route path="/kubernetes/:cluster" element={<ClusterPage />} />
              <Route path="/kubernetes/:cluster/:ns" element={<NamespacePage />} />
              <Route path="/kubernetes/:cluster/:ns/:workload" element={<WorkloadPage />} />
              <Route path="/dashboards/:id" element={<DashboardPage />} />
              <Route path="/databases" element={<DatabasesView />} />
              <Route path="/databases/*" element={<DatabasePage />} />
              <Route path="/:view" element={<ViewRouter />} />
              <Route path="*" element={<Navigate to="/home" replace />} />
            </Routes>
            </Suspense>
          </Layout>
          </ScopeProvider>
        )}
      </AuthGate>
    </BrowserRouter>
  );
}
