import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useRole } from "./useRole";

function mockMe(role: string | null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      role === null
        ? new Response("{}", { status: 401 })
        : new Response(JSON.stringify({ user: { username: "u", role } }), { status: 200 }),
    ),
  );
}

describe("useRole", () => {
  it("viewer is below operator", async () => {
    mockMe("viewer");
    const { result } = renderHook(() => useRole());
    await waitFor(() => expect(result.current.role).toBe("viewer"));
    expect(result.current.atLeast("operator")).toBe(false);
    expect(result.current.atLeast("viewer")).toBe(true);
  });

  it("manager is at least operator but not admin", async () => {
    mockMe("manager");
    const { result } = renderHook(() => useRole());
    await waitFor(() => expect(result.current.role).toBe("manager"));
    expect(result.current.atLeast("operator")).toBe(true);
    expect(result.current.atLeast("admin")).toBe(false);
  });

  it("unknown role does not hide anything (server still checks)", async () => {
    mockMe(null);
    const { result } = renderHook(() => useRole());
    await new Promise((r) => setTimeout(r, 50));
    expect(result.current.role).toBeNull();
    expect(result.current.atLeast("admin")).toBe(true);
  });
});
