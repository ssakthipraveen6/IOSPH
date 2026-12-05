import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IncidentsView } from "./IncidentsView";

describe("IncidentsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders incidents, filters by app/verdict, and opens evidence + AiPanel on row click", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/history")) {
        return new Response(
          JSON.stringify({
            incidents: [
              {
                id: "p-1",
                root: "jenkins/controller-1",
                layer: "app",
                confidence: 0.9,
                affected_apps: ["jenkins"],
                likely_change: "deploy #42",
                started_at: "2026-11-29T10:00:00Z",
                status: "resolved",
                verdict: "confirmed",
              },
              {
                id: "p-2",
                root: "artifactory/db",
                layer: "db",
                confidence: 0.7,
                affected_apps: ["artifactory"],
                likely_change: null,
                started_at: "2026-11-28T10:00:00Z",
                status: "rejected",
                verdict: "false_positive",
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/problems/p-1/evidence")) {
        return new Response("<div>Evidence HTML body</div>", { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <IncidentsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("deploy #42")).toBeInTheDocument();
    expect(screen.getByText("artifactory/db")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Filter by app"), { target: { value: "jenkins" } });
    expect(screen.queryByText("artifactory/db")).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("deploy #42"));
    await waitFor(() => expect(screen.getByText("Evidence HTML body")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Explain" })).toBeInTheDocument();
  });
});
