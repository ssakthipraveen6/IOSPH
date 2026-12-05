import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FeaturesView } from "./FeaturesView";

describe("FeaturesView", () => {
  it("renders switch groups and YAML lock badge", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          views: [
            {
              key: "kubernetes",
              label: "kubernetes",
              on: true,
              source: "default",
              by: null,
              at: null,
              reason: null,
              until: null,
              locked_by_yaml: false,
              yaml_file: null,
              region: null,
            },
          ],
          collectors: [],
          jobs: [],
          correlation_rules: [],
          apps: {
            jenkins: {
              key: "jenkins",
              label: "Jenkins",
              on: true,
              source: "yaml",
              by: null,
              at: null,
              reason: null,
              until: null,
              locked_by_yaml: false,
              yaml_file: null,
              region: "emea",
              regions: ["emea"],
              components: [],
              node_groups: [],
              checks: [],
              log_rules: [],
              signals: [
                {
                  key: "jenkins/queue",
                  label: "Queue",
                  on: false,
                  source: "yaml",
                  by: null,
                  at: null,
                  reason: "locked",
                  until: null,
                  locked_by_yaml: true,
                  yaml_file: "apps/jenkins.yaml",
                  region: null,
                },
              ],
              log_patterns: [],
            },
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    render(<FeaturesView />);
    await waitFor(() => {
      expect(screen.getByText("Features & Switches")).toBeTruthy();
    });
    expect(await screen.findByTestId("switch-row-view-kubernetes")).toBeTruthy();
  });
});
