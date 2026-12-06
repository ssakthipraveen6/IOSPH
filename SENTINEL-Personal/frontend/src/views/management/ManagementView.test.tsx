import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ManagementView } from "./ManagementView";

describe("ManagementView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders INC/RITM/CHANGE per app and filters common issue types by description", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.startsWith("/api/management/missed")) {
        return new Response(JSON.stringify({ apps: [] }), { status: 200 });
      }
      return new Response(
        JSON.stringify({
          days: 30,
          apps: [
            { app: "jenkins", incidents: 2, ritms: 1, changes: 3, availability_pct: 99.5, mttr_minutes: 12 },
            { app: "artifactory", incidents: 1, ritms: 0, changes: 1, availability_pct: 100, mttr_minutes: 5 },
          ],
          tickets: [
            { app: "jenkins", kind: "INC", number: "al-1", description: "Avi VIP timeout", issue_type: "Network / TLS / VIP" },
            { app: "jenkins", kind: "CHG", number: "CHG001", description: "Jenkins upgrade", issue_type: "Upgrade / Patching" },
            { app: "artifactory", kind: "RITM", number: "RITM001", description: "NAS disk resize", issue_type: "Storage / Disk" },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });

    render(
      <MemoryRouter>
        <ManagementView />
      </MemoryRouter>
    );

    expect((await screen.findAllByText("Network / TLS / VIP")).length).toBeGreaterThan(0);
    expect(screen.getByText("INC / RITM / CHANGE per application")).toBeTruthy();
    expect(screen.getByText("Common issue types (by ticket description)")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Filter by ticket description"), { target: { value: "NAS" } });
    expect(screen.queryByText("Network / TLS / VIP")).toBeNull();
    expect(screen.getAllByText("Storage / Disk").length).toBeGreaterThan(0);
  });
});
