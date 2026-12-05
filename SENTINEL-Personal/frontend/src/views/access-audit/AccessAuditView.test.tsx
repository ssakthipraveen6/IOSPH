import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessAuditView } from "./AccessAuditView";

describe("AccessAuditView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Who am I, audit table, and builds filter query string", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/auth/me")) {
        return new Response(
          JSON.stringify({
            user: {
              username: "dev",
              display_name: "Dev Admin",
              role: "admin",
              environments: ["staging", "prod"],
            },
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/audit")) {
        return new Response(
          JSON.stringify({
            events: [
              {
                id: 10,
                at: "2026-11-29T12:00:00Z",
                actor: "alice",
                action: "switch.update",
                target: "app/jenkins",
                detail: { on: false },
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <AccessAuditView />
      </MemoryRouter>
    );

    expect(await screen.findByText("dev")).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByText("staging, prod")).toBeInTheDocument();
    expect(await screen.findByText("switch.update")).toBeInTheDocument();
    expect(screen.getByText('{"on":false}')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Actor"), { target: { value: "alice" } });
    fireEvent.change(screen.getByLabelText("Action prefix"), { target: { value: "fix_action." } });
    fireEvent.change(screen.getByLabelText("Since"), { target: { value: "2026-11-29T00:00:00Z" } });
    fireEvent.change(screen.getByLabelText("Until"), { target: { value: "2026-11-30T00:00:00Z" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));

    await waitFor(() => {
      const auditCalls = fetchSpy.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith("/api/audit"));
      const last = auditCalls[auditCalls.length - 1];
      expect(last).toContain("actor=alice");
      expect(last).toContain("action=fix_action.");
      expect(last).toContain("since=2026-11-29T00%3A00%3A00Z");
      expect(last).toContain("until=2026-11-30T00%3A00%3A00Z");
    });
  });
});
