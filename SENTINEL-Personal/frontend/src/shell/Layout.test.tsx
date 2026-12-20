import { Suspense, lazy, useEffect, useRef } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Layout } from "./Layout";
import { RouteSkeleton } from "./RouteSkeleton";

describe("Layout & Bootstrap", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("does not remount children on env switch and fetches /api/bootstrap instead of ui-config/ping", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/bootstrap")) {
        return new Response(
          JSON.stringify({
            user: { username: "u1", display_name: "U1", role: "viewer", environments: ["prod", "staging"] },
            environments: ["prod", "staging"],
            ui_max_phase: 3,
            views_off: [],
            views_off_detail: {},
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
    });

    let mounts = 0;
    function Probe() {
      const mounted = useRef(false);
      useEffect(() => {
        if (!mounted.current) {
          mounted.current = true;
          mounts += 1;
        }
      }, []);
      return <div data-testid="probe">child</div>;
    }

    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <Layout
          user={{ username: "u1", display_name: "U1", role: "viewer", environments: ["prod", "staging"] }}
          onSignOut={vi.fn()}
        >
          <Probe />
        </Layout>
      </MemoryRouter>
    );

    expect(screen.getByTestId("probe")).toBeInTheDocument();
    expect(mounts).toBe(1);
    // Status page for user teams: a header link, not a menu entry (the menu stays at 33).
    expect(screen.getByTestId("header-status-link").getAttribute("href")).toBe("/status");

    await user.click(screen.getByRole("button", { name: "STG" }));
    expect(mounts).toBe(1);

    const urls = fetchSpy.mock.calls.map(([u]) => String(u));
    expect(urls.some((u) => u.endsWith("/api/bootstrap"))).toBe(true);
    expect(urls.some((u) => u.endsWith("/api/ui-config"))).toBe(false);
    expect(urls.some((u) => u.endsWith("/api/ping"))).toBe(false);
  });

  it("shows RouteSkeleton while a lazy route is loading", async () => {
    let resolveLazy!: (m: { default: () => JSX.Element }) => void;
    const LazyView = lazy(
      () =>
        new Promise<{ default: () => JSX.Element }>((resolve) => {
          resolveLazy = resolve;
        })
    );

    const { container } = render(
      <Suspense fallback={<RouteSkeleton />}>
        <LazyView />
      </Suspense>
    );

    expect(container.querySelectorAll("[data-skeleton]").length).toBeGreaterThanOrEqual(4);
    resolveLazy({ default: () => <div>Ready</div> });
    await waitFor(() => expect(screen.getByText("Ready")).toBeInTheDocument());
  });
});
