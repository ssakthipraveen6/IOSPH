import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DriftPanel } from "./DriftPanel";

describe("DriftPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists drift findings with what to do", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          generated_at: "2026-12-05T10:00:00Z",
          warnings: 1,
          counts: { avi_member_not_in_inventory: 1 },
          discovery: { avi_links: 3, avi_last_seen: "2026-12-05T09:59:00Z", stale_links: 0 },
          findings: [
            {
              kind: "avi_member_not_in_inventory",
              severity: "warning",
              item: "rogue-01",
              apps: ["jenkins"],
              detail: "rogue-01 is a pool member of Avi virtual service jenkins-vs but is in no hosts file.",
              fix: "Add rogue-01 to hosts/jenkins.ini, or remove it from the pool.",
            },
          ],
        }),
        { status: 200 },
      ),
    );
    render(<DriftPanel />);
    expect(await screen.findByText("rogue-01")).toBeInTheDocument();
    expect(screen.getByText("Avi pool member in no hosts file")).toBeInTheDocument();
    expect(screen.getByText(/Add rogue-01 to hosts\/jenkins.ini/)).toBeInTheDocument();
  });

  it("says so when there is no drift", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ generated_at: "x", warnings: 0, counts: {}, findings: [], discovery: { avi_links: 0, avi_last_seen: null, stale_links: 0 } }), { status: 200 }),
    );
    render(<DriftPanel />);
    expect(await screen.findByText("No drift found.")).toBeInTheDocument();
    expect(screen.getByText(/Avi discovery has not run yet/)).toBeInTheDocument();
  });
});
