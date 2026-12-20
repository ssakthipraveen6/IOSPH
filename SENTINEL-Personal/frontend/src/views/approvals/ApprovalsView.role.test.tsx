import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalsView } from "./ApprovalsView";

function mock(role: string) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/auth/me")) return new Response(JSON.stringify({ user: { username: "u1", role } }), { status: 200 });
      if (url.endsWith("/api/approvals")) {
        return new Response(
          JSON.stringify({
            requests: [
              { id: "a", kind: "fix_action", requested_by: "op1", state: "approved", priority: null, risk: "low", subject: { component_id: "x/y", action_id: "z" } },
              { id: "b", kind: "fix_action", requested_by: "op1", state: "pending", priority: null, risk: "low", subject: { component_id: "x/y", action_id: "z" } },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    }),
  );
}

describe("ApprovalsView role", () => {
  it("viewer sees no Run / Approve / Reject buttons", async () => {
    mock("viewer");
    render(<ApprovalsView />);
    await screen.findAllByText(/op1/i);
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("button", { name: /^run$/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /reject/i })).toBeNull();
  });

  it("operator sees Run and Approve", async () => {
    mock("operator");
    render(<ApprovalsView />);
    expect(await screen.findByRole("button", { name: /^run$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /approve/i })).toBeInTheDocument();
  });
});
