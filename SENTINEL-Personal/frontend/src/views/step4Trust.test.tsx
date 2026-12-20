import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { initialEnv } from "../api/client";
import { Freshness } from "../shared/Freshness";

describe("Step 4 Freshness and deep link env", () => {
  it("Freshness renders green <2m, amber <10m, red >=10m or degraded", () => {
    const now = Date.now();
    const { rerender } = render(<Freshness updatedAt={new Date(now - 30_000).toISOString()} source="probe" />);
    expect(screen.getByTestId("freshness-badge").style.color).toBe("var(--ok)");

    rerender(<Freshness updatedAt={new Date(now - 5 * 60_000).toISOString()} source="probe" />);
    expect(screen.getByTestId("freshness-badge").style.color).toBe("var(--warn)");

    rerender(<Freshness updatedAt={new Date(now - 20 * 60_000).toISOString()} source="probe" />);
    expect(screen.getByTestId("freshness-badge").style.color).toBe("var(--crit)");

    rerender(<Freshness degraded />);
    expect(screen.getByTestId("freshness-badge")).toHaveTextContent("degraded");
  });

  it("initialEnv prefers valid ?env= from URL and falls back on unknown env", () => {
    window.history.replaceState(null, "", "/estate?env=stg_demo");
    expect(initialEnv(["prod", "staging", "stg_demo"])).toBe("stg_demo");

    window.history.replaceState(null, "", "/estate?env=unknown_env");
    expect(initialEnv(["prod", "staging"])).toBe("prod");

    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <div />
        </MemoryRouter>
      </QueryClientProvider>
    );
  });
});
