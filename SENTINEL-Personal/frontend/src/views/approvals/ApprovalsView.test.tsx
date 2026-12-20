import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApprovalsView } from "./ApprovalsView";

describe("ApprovalsView", () => {
  it("shows Run button for approved fix_action and displays output", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/approvals")) {
        return new Response(
          JSON.stringify({
            requests: [
              {
                id: "req-1",
                kind: "fix_action",
                requested_by: "op1",
                state: "approved",
                priority: null,
                risk: "normal",
                subject: { component_id: "jenkins/controller-1", action_id: "restart_agent" },
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/actions/req-1/run")) {
        return new Response(
          JSON.stringify({ id: "run-1", state: "done", output_tail: "service restarted ok" }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ApprovalsView />);
    const runBtn = await screen.findByRole("button", { name: /run/i });
    await userEvent.click(runBtn);

    await waitFor(() => {
      expect(screen.getByText(/service restarted ok/i)).toBeInTheDocument();
    });
  });

  it("shows the reason when a Run fails", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/approvals")) {
        return new Response(
          JSON.stringify({
            requests: [
              {
                id: "req-2",
                kind: "fix_action",
                requested_by: "op1",
                state: "approved",
                priority: null,
                risk: "normal",
                subject: { component_id: "jenkins/controller-1", action_id: "restart_agent" },
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/actions/req-2/run")) {
        return new Response(JSON.stringify({ detail: "Jenkins is not set up for fix actions" }), { status: 403 });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ApprovalsView />);
    const runBtn = await screen.findByRole("button", { name: /run/i });
    await userEvent.click(runBtn);

    expect(await screen.findByRole("alert")).toHaveTextContent(/Run failed: Jenkins is not set up/i);
  });

  it("requires 10+ chars reason before enabling reject/override submit", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          requests: [
            {
              id: "req-2",
              kind: "fix_action",
              requested_by: "op1",
              state: "pending",
              priority: null,
              risk: "normal",
              approvals: [{ by: "op2", role: "operator" }],
              needed_roles: ["operator", "manager"],
            },
          ],
        }),
        { status: 200 },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ApprovalsView />);
    const rejectBtn = await screen.findByRole("button", { name: /^reject$/i });
    await userEvent.click(rejectBtn);

    const confirmBtn = screen.getByRole("button", { name: /confirm reject/i });
    expect(confirmBtn).toBeDisabled();

    const input = screen.getByPlaceholderText(/reason/i);
    await userEvent.type(input, "Too short");
    expect(confirmBtn).toBeDisabled();

    await userEvent.type(input, " - valid detailed reason");
    expect(confirmBtn).toBeEnabled();
  });
});
