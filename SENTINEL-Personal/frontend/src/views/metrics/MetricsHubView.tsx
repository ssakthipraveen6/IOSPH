import { Tabs } from "../../shared/Tabs";
import { DashboardsView } from "../dashboards/DashboardsView";
import { MetricsView } from "./MetricsView";

const TABS = [
  { id: "explore", label: "Explore" },
  { id: "dashboards", label: "Saved dashboards" },
];

/** Consolidated Metrics & dashboards view with Explore and Saved dashboards tabs. */
export function MetricsHubView() {
  return (
    <Tabs tabs={TABS} defaultTab="explore">
      {(active) => (active === "dashboards" ? <DashboardsView /> : <MetricsView />)}
    </Tabs>
  );
}
