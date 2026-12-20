import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FixActionsView } from "./FixActionsView";

describe("FixActionsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders catalogue and sends request on click", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/actions/catalogue")) {
        return new Response(
          JSON.stringify({
            actions: [
              {
                component_id: "jenkins/controller-1",
                app: "jenkins",
                action_id: "restart-jenkins",
                title: "Restart Jenkins",
                type: "ssh",
                risk: "normal",
                target: "jnk-ctl-01",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/approvals")) {
        return new Response(JSON.stringify({ requests: [] }), { status: 200 });
      }
      if (url.endsWith("/api/actions/request") && init?.method === "POST") {
        return new Response(JSON.stringify({ id: "req-1", state: "pending" }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <FixActionsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Restart Jenkins")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Request" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Request sent for approval"));
    const postCall = fetchSpy.mock.calls.find(([u]) => String(u).endsWith("/api/actions/request"));
    expect(postCall).toBeTruthy();
    expect(JSON.parse(String(postCall?.[1]?.body))).toEqual({
      component_id: "jenkins/controller-1",
      action_id: "restart-jenkins",
    });
  });

  it("shows API error when request fails", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/actions/catalogue")) {
        return new Response(
          JSON.stringify({
            actions: [
              {
                component_id: "jenkins/controller-1",
                app: "jenkins",
                action_id: "restart-jenkins",
                title: "Restart Jenkins",
                type: "ssh",
                risk: "normal",
                target: "jnk-ctl-01",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/approvals")) {
        return new Response(JSON.stringify({ requests: [] }), { status: 200 });
      }
      if (url.endsWith("/api/actions/request") && init?.method === "POST") {
        return new Response(JSON.stringify({ detail: "Operator role required" }), { status: 403 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <FixActionsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Restart Jenkins")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Request" }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Operator role required"));
  });

  it("lets an admin reset the run limit after a run is refused", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/actions/catalogue")) return new Response(JSON.stringify({ actions: [] }), { status: 200 });
      if (url.endsWith("/api/auth/me")) return new Response(JSON.stringify({ user: { username: "adm", role: "admin" } }), { status: 200 });
      if (url.endsWith("/api/approvals"))
        return new Response(
          JSON.stringify({ requests: [{ id: "r1", kind: "fix_action", requested_by: "op", state: "approved", risk: "low", subject: { component_id: "jenkins/ctl", action_id: "clear-ws" }, approvals: [] }] }),
          { status: 200 }
        );
      if (url.endsWith("/api/actions/r1/run"))
        return new Response(JSON.stringify({ detail: "Too many runs of this fix in the last hour. Ask an Admin to reset." }), { status: 429 });
      if (url.endsWith("/api/actions/breaker/reset") && init?.method === "POST") return new Response(JSON.stringify({ reset: true }), { status: 200 });
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <FixActionsView />
      </MemoryRouter>
    );
    const runButtons = await screen.findAllByRole("button", { name: "Run" });
    fireEvent.click(runButtons[runButtons.length - 1]);
    fireEvent.click(await screen.findByRole("button", { name: "Reset run limit" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Run limit reset for clear-ws"));
    const post = fetchSpy.mock.calls.find(([u]) => String(u).endsWith("/api/actions/breaker/reset"));
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ component_id: "jenkins/ctl", action_id: "clear-ws" });
  });

  it("shows template-library entries without a Request button", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/actions/catalogue")) {
        return new Response(
          JSON.stringify({
            actions: [
              {
                component_id: "template/restart_svc",
                app: "platform",
                action_id: "restart_svc",
                title: "Restart service",
                type: "ssh",
                risk: "normal",
                target: "restart.sh {service}",
                template: true,
                requestable: false,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/approvals")) return new Response(JSON.stringify({ requests: [] }), { status: 200 });
      return new Response("{}", { status: 404 });
    });
    render(
      <MemoryRouter>
        <FixActionsView />
      </MemoryRouter>
    );
    expect(await screen.findByText("Restart service")).toBeInTheDocument();
    expect(screen.getByText("Template, used from app YAML")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request" })).toBeNull();
  });
});
