import { Tabs } from "../../shared/Tabs";
import { ExcelDashboardsView } from "../excel-dashboards/ExcelDashboardsView";
import { ReportsView } from "./ReportsView";

const TABS = [
  { id: "scheduled", label: "Scheduled reports" },
  { id: "excel", label: "Excel app dashboards" },
];

/** Consolidated Reports & exports view with Scheduled reports and Excel app dashboards tabs. */
export function ReportsHubView() {
  return (
    <Tabs tabs={TABS} defaultTab="scheduled">
      {(active) => (active === "excel" ? <ExcelDashboardsView /> : <ReportsView />)}
    </Tabs>
  );
}
