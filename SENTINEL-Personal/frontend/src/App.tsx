import { lazy, Suspense } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import { AuthGate } from "./auth/AuthGate";
import { Layout } from "./shell/Layout";
import { ALL_NAV_IDS } from "./shell/nav";
import { RouteSkeleton } from "./shell/RouteSkeleton";
import { useBootstrap } from "./shell/useBootstrap";

// Each view is loaded on first use, so the login page and Home load faster.
const AlertRulesView = lazy(() => import("./views/alert-rules/AlertRulesView").then((m) => ({ default: m.AlertRulesView })));
const AlertsView = lazy(() => import("./views/alerts/AlertsView").then((m) => ({ default: m.AlertsView })));
const ApprovalsView = lazy(() => import("./views/approvals/ApprovalsView").then((m) => ({ default: m.ApprovalsView })));
const FixActionsView = lazy(() => import("./views/fix-actions/FixActionsView").then((m) => ({ default: m.FixActionsView })));
const AccessAuditView = lazy(() => import("./views/access-audit/AccessAuditView").then((m) => ({ default: m.AccessAuditView })));
const AppPage = lazy(() => import("./views/apps/AppPage").then((m) => ({ default: m.AppPage })));
const AppsList = lazy(() => import("./views/apps/AppsList").then((m) => ({ default: m.AppsList })));
const AskView = lazy(() => import("./views/ask/AskView").then((m) => ({ default: m.AskView })));
const NetworkEdgeView = lazy(() => import("./views/network-edge/NetworkEdgeView").then((m) => ({ default: m.NetworkEdgeView })));
const StorageView = lazy(() => import("./views/storage/StorageView").then((m) => ({ default: m.StorageView })));
const CapacityView = lazy(() => import("./views/capacity/CapacityView").then((m) => ({ default: m.CapacityView })));
const ChangesView = lazy(() => import("./views/changes/ChangesView").then((m) => ({ default: m.ChangesView })));
const CollectorsView = lazy(() => import("./views/collectors/CollectorsView").then((m) => ({ default: m.CollectorsView })));
const DashboardPage = lazy(() => import("./views/dashboards/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const DashboardsView = lazy(() => import("./views/dashboards/DashboardsView").then((m) => ({ default: m.DashboardsView })));
const ExcelDashboardsView = lazy(() => import("./views/excel-dashboards/ExcelDashboardsView").then((m) => ({ default: m.ExcelDashboardsView })));
const DatabasePage = lazy(() => import("./views/databases/DatabasePage").then((m) => ({ default: m.DatabasePage })));
const DatabasesView = lazy(() => import("./views/databases/DatabasesView").then((m) => ({ default: m.DatabasesView })));
const DemoView = lazy(() => import("./views/demo/DemoView").then((m) => ({ default: m.DemoView })));
const FeaturesView = lazy(() => import("./views/settings/FeaturesView").then((m) => ({ default: m.FeaturesView })));
const HealthChecksView = lazy(() => import("./views/health-checks/HealthChecksView").then((m) => ({ default: m.HealthChecksView })));
const HomeView = lazy(() => import("./views/home/HomeView").then((m) => ({ default: m.HomeView })));
const HostPage = lazy(() => import("./views/hosts/HostPage").then((m) => ({ default: m.HostPage })));
const HostsList = lazy(() => import("./views/hosts/HostsList").then((m) => ({ default: m.HostsList })));
const ImpactView = lazy(() => import("./views/impact/ImpactView").then((m) => ({ default: m.ImpactView })));
const ReadinessView = lazy(() => import("./views/readiness/ReadinessView").then((m) => ({ default: m.ReadinessView })));
const ServicesView = lazy(() => import("./views/traces/ServicesView").then((m) => ({ default: m.ServicesView })));
const TracesView = lazy(() => import("./views/traces/TracesView").then((m) => ({ default: m.TracesView })));
const IssuesView = lazy(() => import("./views/issues/IssuesView").then((m) => ({ default: m.IssuesView })));
const CorrelationView = lazy(() => import("./views/correlation/CorrelationView").then((m) => ({ default: m.CorrelationView })));
const IncidentsView = lazy(() => import("./views/incidents/IncidentsView").then((m) => ({ default: m.IncidentsView })));
const InventoryView = lazy(() => import("./views/inventory/InventoryView").then((m) => ({ default: m.InventoryView })));
const ClusterPage = lazy(() => import("./views/kubernetes/ClusterPage").then((m) => ({ default: m.ClusterPage })));
const KubernetesView = lazy(() => import("./views/kubernetes/KubernetesView").then((m) => ({ default: m.KubernetesView })));
const NamespacePage = lazy(() => import("./views/kubernetes/NamespacePage").then((m) => ({ default: m.NamespacePage })));
const WorkloadPage = lazy(() => import("./views/kubernetes/WorkloadPage").then((m) => ({ default: m.WorkloadPage })));
const LicencesView = lazy(() => import("./views/licences/LicencesView").then((m) => ({ default: m.LicencesView })));
const LogsView = lazy(() => import("./views/logs/LogsView").then((m) => ({ default: m.LogsView })));
const MaintenanceView = lazy(() => import("./views/maintenance/MaintenanceView").then((m) => ({ default: m.MaintenanceView })));
const ManagementView = lazy(() => import("./views/management/ManagementView").then((m) => ({ default: m.ManagementView })));
const MetricsView = lazy(() => import("./views/metrics/MetricsView").then((m) => ({ default: m.MetricsView })));
const PlatformHealthView = lazy(() => import("./views/platform-health/PlatformHealthView").then((m) => ({ default: m.PlatformHealthView })));
const ProblemsView = lazy(() => import("./views/problems/ProblemsView").then((m) => ({ default: m.ProblemsView })));
const ReportsView = lazy(() => import("./views/reports/ReportsView").then((m) => ({ default: m.ReportsView })));
const SecurityView = lazy(() => import("./views/security/SecurityView").then((m) => ({ default: m.SecurityView })));
const SettingsView = lazy(() => import("./views/settings/SettingsView").then((m) => ({ default: m.SettingsView })));
const SlosView = lazy(() => import("./views/slos/SlosView").then((m) => ({ default: m.SlosView })));
const StatusView = lazy(() => import("./views/status/StatusView").then((m) => ({ default: m.StatusView })));
const VersionsView = lazy(() => import("./views/versions/VersionsView").then((m) => ({ default: m.VersionsView })));

function ViewRouter() {
  const { view } = useParams<{ view: string }>();
  const boot = useBootstrap();
  const viewsOff = boot.data?.views_off_detail ?? {};

  if (!view || !ALL_NAV_IDS.has(view)) {
    return <Navigate to="/home" replace />;
  }
  if (viewsOff[view]) {
    const info = viewsOff[view];
    return (
      <div style={{ padding: 20, border: "1px solid var(--line)", borderRadius: 6, background: "var(--panel)" }}>
        <p style={{ margin: 0, fontSize: 14 }}>
          This view is switched off by {info.by ?? "admin"}
          {info.at ? ` on ${new Date(info.at).toLocaleString()}` : ""}: {info.reason ?? "No reason given"}
        </p>
        <p style={{ marginTop: 10, fontSize: 13 }}>
          <Link to="/features" style={{ color: "var(--brand)" }}>Manage in Features</Link>
        </p>
      </div>
    );
  }
  if (view === "home") {
    return <HomeView />;
  }
  if (view === "apps") {
    return <AppsList />;
  }
  if (view === "hosts") {
    return <HostsList />;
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
  if (view === "alert-rules") {
    return <AlertRulesView />;
  }
  if (view === "maintenance") {
    return <MaintenanceView />;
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
    return <SettingsView />;
  }
  if (view === "features") {
    return <FeaturesView />;
  }
  if (view === "security") {
    return <SecurityView />;
  }
  if (view === "changes") {
    return <ChangesView />;
  }
  if (view === "approvals") {
    return <ApprovalsView />;
  }
  if (view === "problems") {
    return <ProblemsView />;
  }
  if (view === "impact") {
    return <ImpactView />;
  }
  if (view === "readiness") {
    return <ReadinessView />;
  }
  if (view === "services") {
    return <ServicesView />;
  }
  if (view === "traces") {
    return <TracesView />;
  }
  if (view === "issues") {
    return <IssuesView />;
  }
  if (view === "correlation") {
    return <CorrelationView />;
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
  if (view === "fix-actions") {
    return <FixActionsView />;
  }
  if (view === "access-audit") {
    return <AccessAuditView />;
  }
  if (view === "metrics") {
    return <MetricsView />;
  }
  if (view === "incidents") {
    return <IncidentsView />;
  }
  if (view === "ask") {
    return <AskView />;
  }
  if (view === "management") {
    return <ManagementView />;
  }
  if (view === "slos") {
    return <SlosView />;
  }
  if (view === "dashboards") {
    return <DashboardsView />;
  }
  if (view === "excel-dashboards") {
    return <ExcelDashboardsView />;
  }
  if (view === "capacity") {
    return <CapacityView />;
  }
  if (view === "reports") {
    return <ReportsView />;
  }
  if (view === "status") {
    return <StatusView />;
  }
  if (view === "demo") {
    return <DemoView />;
  }
  return <div style={{ color: "var(--muted)" }}>View: {view}</div>;
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthGate>
        {({ user, signOut }) => (
          <Layout user={user} onSignOut={signOut}>
            <Suspense fallback={<RouteSkeleton />}>
            <Routes>
              <Route path="/" element={<Navigate to="/home" replace />} />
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
        )}
      </AuthGate>
    </BrowserRouter>
  );
}
