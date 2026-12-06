import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AlertsView } from "./AlertsView";

function mockFetch(role: string, acked: { value: string | null }, rotaSync: unknown = null, dynatrace: unknown = {}) {
  return vi.fn(async (url: string, init?: RequestInit) => {
    const u = String(url);
    const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { "Content-Type": "application/json" } });
    if (u.startsWith("/api/inbox/a1/ack")) {
      acked.value = "op";
      expect(init?.method).toBe("POST");
      return json({ id: "a1", acknowledged_by: "op" });
    }
    if (u.startsWith("/api/inbox"))
      return json({ items: [{ id: "a1", component_id: "jenkins/db", rule_id: "r1", severity: "critical", started_at: "2026-12-01T10:00:00Z", acknowledged_by: acked.value, escalated_at: null }] });
    if (u.startsWith("/api/oncall/current"))
      return json({ region: "UTC", escalation_after_min: 15, fallback_email: null, shift: { date: "2026-12-01", primary: "p@corp", secondary: "sec@corp", manager: "m@corp" }, rota_sync: rotaSync });
    if (u.startsWith("/api/auth/me")) return json({ user: { username: "op", role } });
    if (u.startsWith("/api/dynatrace/problems")) return json(dynatrace);
    return json({});
  });
}

describe("AlertsView", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows who is on call and lets an operator acknowledge", async () => {
    const acked = { value: null as string | null };
    vi.stubGlobal("fetch", mockFetch("operator", acked));
    render(
      <MemoryRouter>
        <AlertsView />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByTestId("oncall-now")).toHaveTextContent("sec@corp"));
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(screen.getByText("Acknowledged by op")).toBeInTheDocument());
    expect(screen.queryByLabelText("Upload on-call rota")).toBeNull();
  });

  it("hides acknowledge from viewers", async () => {
    vi.stubGlobal("fetch", mockFetch("viewer", { value: null }));
    render(
      <MemoryRouter>
        <AlertsView />
      </MemoryRouter>
    );
    expect(await screen.findByText("Not acknowledged")).toBeInTheDocument();
  });

  it("says when reading the rota from the wiki failed", async () => {
    const sync = { every_min: 60, last: { at: "2026-12-05T08:00:00Z", ok: false, saved: 0, error: "the wiki refused the credentials (HTTP 401)" } };
    vi.stubGlobal("fetch", mockFetch("viewer", { value: null }, sync));
    render(
      <MemoryRouter>
        <AlertsView />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByTestId("rota-sync")).toHaveTextContent("every 60 minutes"));
    expect(screen.getByTestId("rota-sync")).toHaveTextContent("refused the credentials (HTTP 401)");
  });

  it("lists open Dynatrace problems when the feed is set up", async () => {
    const feed = {
      configured: true,
      sync: { at: "2026-12-05T08:00:00Z", ok: false, error: "Dynatrace not read: HTTP 401", count: 1 },
      items: [
        {
          id: "P-1", display_id: "P-2612051", title: "Response time degradation", severity: "PERFORMANCE",
          impact: "SERVICES", started_at: "2026-12-05T07:40:00Z", apps: ["jenkins"], zones: ["DevOps"],
          entities: ["jenkins-web"], url: "https://dt.corp/#problems/problemdetails;pid=P-1",
        },
      ],
    };
    vi.stubGlobal("fetch", mockFetch("viewer", { value: null }, null, feed));
    render(
      <MemoryRouter>
        <AlertsView />
      </MemoryRouter>
    );
    const section = await screen.findByTestId("dynatrace-problems");
    expect(section).toHaveTextContent("From Dynatrace (1 open)");
    expect(section).toHaveTextContent("HTTP 401");
    expect(screen.getByRole("link", { name: /Response time degradation/ })).toHaveAttribute("href", feed.items[0].url);
  });
});

describe("AlertsView ?id= focus", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows only the linked alert, or says it has cleared", async () => {
    vi.stubGlobal("fetch", mockFetch("viewer", { value: null }));
    const { unmount } = render(
      <MemoryRouter initialEntries={["/alerts?id=a1"]}>
        <AlertsView />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByTestId("alert-focus")).toHaveTextContent("Showing alert a1"));
    unmount();
    render(
      <MemoryRouter initialEntries={["/alerts?id=gone-1"]}>
        <AlertsView />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByTestId("alert-focus")).toHaveTextContent("no longer in the inbox"));
  });
});
