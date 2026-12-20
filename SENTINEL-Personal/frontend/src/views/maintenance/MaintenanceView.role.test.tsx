import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { MaintenanceView } from "./MaintenanceView";

function mock(role: string) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/auth/me")) return new Response(JSON.stringify({ user: { username: "u1", role } }), { status: 200 });
      if (url.endsWith("/api/maintenance")) return new Response(JSON.stringify({ windows: [] }), { status: 200 });
      return new Response("{}", { status: 404 });
    }),
  );
}

describe("MaintenanceView role", () => {
  it("viewer has no New window button", async () => {
    mock("viewer");
    render(<MemoryRouter><MaintenanceView embedded /></MemoryRouter>);
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.queryByRole("button", { name: /new window/i })).toBeNull();
  });

  it("operator has the New window button", async () => {
    mock("operator");
    render(<MemoryRouter><MaintenanceView embedded /></MemoryRouter>);
    expect(await screen.findByRole("button", { name: /new window/i })).toBeInTheDocument();
  });
});
