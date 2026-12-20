import { Tabs } from "../../shared/Tabs";
import { ServicesView } from "./ServicesView";
import { TracesView } from "./TracesView";

const TABS = [
  { id: "traces", label: "Traces" },
  { id: "services", label: "Services" },
];

/** Consolidated Tracing view with Traces and Services tabs. */
export function TracingView() {
  return (
    <Tabs tabs={TABS} defaultTab="traces">
      {(active) => (active === "services" ? <ServicesView /> : <TracesView />)}
    </Tabs>
  );
}
