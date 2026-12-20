import { Tabs } from "../../shared/Tabs";
import { ScorecardView } from "../scorecard/ScorecardView";
import { SlosView } from "../slos/SlosView";
import { ManagementView } from "./ManagementView";

const TABS = [
  { id: "summary", label: "Summary" },
  { id: "scorecard", label: "Scorecard" },
  { id: "slos", label: "SLOs" },
];

/** Consolidated Management summary view with Summary, Scorecard, and SLOs tabs. */
export function ManagementHubView() {
  return (
    <Tabs tabs={TABS} defaultTab="summary">
      {(active) => {
        if (active === "scorecard") return <ScorecardView />;
        if (active === "slos") return <SlosView />;
        return <ManagementView />;
      }}
    </Tabs>
  );
}
