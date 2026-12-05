import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DemoView } from "./DemoView";

describe("DemoView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders demo banner, demo app tiles, issues and switch state", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/demo/health")) {
        return new Response(
          JSON.stringify({
            demo: true,
            apps: [{ app_id: "jenkins", status: "warning", counts: {}, worst: ["jenkins/vip"] }],
            issues: [{ component_id: "jenkins/vip", status: "warning", reason: "Pool members degraded" }],
            degraded: false,
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/demo/problems")) {
        return new Response(
          JSON.stringify({ demo: true, problems: [{ id: "dp-1", root: "jenkins/db", severity: "P2" }] }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/switches")) {
        return new Response(JSON.stringify({ views: [{ key: "demo", label: "demo", on: true, source: "default" }] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <DemoView />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Demo data, not from any real system/i)).toBeInTheDocument();
    expect(await screen.findByText("jenkins")).toBeInTheDocument();
    expect(await screen.findByText("Pool members degraded")).toBeInTheDocument();
    expect(await screen.findByText("jenkins/db")).toBeInTheDocument();
    expect(await screen.findByText(/demo: ON/)).toBeInTheDocument();
  });
});
