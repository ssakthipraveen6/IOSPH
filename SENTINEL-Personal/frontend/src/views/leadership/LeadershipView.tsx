import { Tabs } from "../../shared/Tabs";
import { LeadershipSummary } from "./LeadershipSummary";
import { SharedInfraPanel } from "./SharedInfraPanel";

const TABS = [
  { id: "summary", label: "Summary" },
  { id: "shared", label: "Shared infra: not ours, affects us" },
];

/** Report > Leadership: one page on our DevOps tools, and the shared infra other teams own. */
export function LeadershipView() {
  return (
    <Tabs tabs={TABS} defaultTab="summary">
      {(active) => (active === "shared" ? <SharedInfraPanel /> : <LeadershipSummary />)}
    </Tabs>
  );
}
