import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReportsView } from "./ReportsView";

describe("ReportsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders schedules, recipients, add/save PUT and preview buttons", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/reports")) {
        return new Response(
          JSON.stringify({
            schedules: [{ kind: "weekly", day: 1, hour: 9, minute: 0, timezone: "UTC" }],
            recipients: ["ops@example.com"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/reports/schedules") && init?.method === "PUT") {
        return new Response(JSON.stringify({ schedules: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ReportsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("ops@example.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preview weekly" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Preview monthly" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add schedule" }));
    fireEvent.click(screen.getByRole("button", { name: "Save schedules" }));

    await waitFor(() => {
      const put = fetchSpy.mock.calls.find(([u, i]) => String(u).endsWith("/api/reports/schedules") && i?.method === "PUT");
      expect(put).toBeTruthy();
      const body = JSON.parse(String(put?.[1]?.body));
      expect(body.schedules).toHaveLength(2);
    });
  });

  it("displays 409 duplicate error from PUT /api/reports/schedules", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/reports")) {
        return new Response(
          JSON.stringify({
            schedules: [{ kind: "weekly", day: 1, hour: 9, minute: 0, timezone: "UTC" }],
            recipients: ["ops@example.com"],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/reports/schedules") && init?.method === "PUT") {
        return new Response(JSON.stringify({ detail: "Duplicate schedule" }), { status: 409 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ReportsView />
      </MemoryRouter>
    );
    expect(await screen.findByText("ops@example.com")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add schedule" }));
    fireEvent.click(screen.getByRole("button", { name: "Save schedules" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Duplicate schedule");
  });
});
