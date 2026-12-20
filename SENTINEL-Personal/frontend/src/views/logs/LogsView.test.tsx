import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { LogsView } from "./LogsView";

describe("LogsView", () => {
  it("renders log lines and Load more button", async () => {
    vi.stubGlobal(
      "fetch",
      // a new Response per call: the page also reads /api/auth/me, and a body can be read once
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            lines: [
              {
                at: "2026-11-29T10:00:00Z",
                app: "jenkins",
                component: "jenkins/ctl",
                host: "h1",
                level: "ERROR",
                message: "NullPointerException",
              },
            ],
            next_before: "2026-11-29T10:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter>
        <LogsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("NullPointerException")).toBeVisible();
    expect(screen.getByRole("button", { name: "Load more" })).toBeVisible();
  });
});
