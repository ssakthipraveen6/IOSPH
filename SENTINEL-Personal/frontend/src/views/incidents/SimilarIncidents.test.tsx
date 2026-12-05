import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SimilarIncidents } from "./SimilarIncidents";

describe("SimilarIncidents", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("lists matches with the reason and opens one", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            items: [{ id: "p-9", root: "jenkins/db", layer: "database", started_at: "2026-11-20T10:00:00Z", likely_change: "CHG7", verdict: "confirmed", score: 0.82, why: "same component jenkins/db" }],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    const onOpen = vi.fn();
    render(
      <MemoryRouter>
        <SimilarIncidents problemId="p-1" onOpen={onOpen} />
      </MemoryRouter>
    );
    expect(await screen.findByText(/same component jenkins\/db/)).toBeInTheDocument();
    expect(screen.getByText(/Match 82%/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "p-9" }));
    expect(onOpen).toHaveBeenCalledWith("p-9");
  });
});
