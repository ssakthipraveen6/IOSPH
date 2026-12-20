import { Tabs } from "../../shared/Tabs";
import { ApprovalsView } from "../approvals/ApprovalsView";
import { FixActionsView } from "../fix-actions/FixActionsView";

const TABS = [
  { id: "pending", label: "Pending & history" },
  { id: "catalogue", label: "Catalogue" },
];

/** Consolidated Actions & approvals view with Pending/History and Catalogue tabs. */
export function ActionsView() {
  return (
    <Tabs tabs={TABS} defaultTab="pending">
      {(active) => (active === "catalogue" ? <FixActionsView /> : <ApprovalsView />)}
    </Tabs>
  );
}
