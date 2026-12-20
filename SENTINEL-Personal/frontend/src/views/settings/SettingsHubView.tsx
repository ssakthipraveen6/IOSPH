import { Tabs } from "../../shared/Tabs";
import { FeaturesView } from "./FeaturesView";
import { SettingsView } from "./SettingsView";

const TABS = [
  { id: "settings", label: "Settings" },
  { id: "features", label: "Features" },
];

/** Consolidated Settings view with Settings and Features tabs. */
export function SettingsHubView() {
  return (
    <Tabs tabs={TABS} defaultTab="settings">
      {(active) => (active === "features" ? <FeaturesView /> : <SettingsView />)}
    </Tabs>
  );
}
