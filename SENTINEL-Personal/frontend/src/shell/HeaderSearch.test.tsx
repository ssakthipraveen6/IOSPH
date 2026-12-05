import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FindAsset } from "./FindAsset";
import { QuickSearch } from "./QuickSearch";

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function wrap(ui: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={["/home"]}>
      {ui}
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("Quick search", () => {
  it("opens with Ctrl+K and jumps to a page", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true,
      json: async () => (url.includes("ping") ? { ui_max_phase: 3 } : { views_off: ["capacity"] }),
    })));
    wrap(<QuickSearch />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = await screen.findByLabelText("Go to page");
    fireEvent.change(input, { target: { value: "hosts" } });
    expect(screen.getByRole("option", { name: /Hosts/ })).toBeInTheDocument();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByTestId("where").textContent).toBe("/hosts");
  });

  it("does not list pages switched off on the Features page", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => ({
      ok: true,
      json: async () => (url.includes("ping") ? { ui_max_phase: 3 } : { views_off: ["capacity"] }),
    })));
    wrap(<QuickSearch />);
    fireEvent.click(screen.getByRole("button", { name: /Quick search/ }));
    const input = await screen.findByLabelText("Go to page");
    await waitFor(() => {
      fireEvent.change(input, { target: { value: "capacity" } });
      expect(screen.getByText("No page matches.")).toBeInTheDocument();
    });
  });
});

describe("Find asset", () => {
  it("searches the API and opens the chosen asset", async () => {
    const fetchMock = vi.fn(async (url: string) => ({ url,
      ok: true,
      status: 200,
      json: async () => ({
        results: [{ kind: "host", id: "jnk-ctl-01", label: "jnk-ctl-01", detail: "10.0.0.5 · linux", link: "/hosts/jnk-ctl-01" }],
      }),
    }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<FindAsset />);
    fireEvent.change(screen.getByLabelText("Find asset"), { target: { value: "10.0.0" } });
    const hit = await screen.findByText("jnk-ctl-01");
    expect(String(fetchMock.mock.calls[0][0])).toBe("/api/search?q=10.0.0");
    fireEvent.mouseDown(hit);
    expect(screen.getByTestId("where").textContent).toBe("/hosts/jnk-ctl-01");
  });

  it("says when nothing matches", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ results: [] }) })));
    wrap(<FindAsset />);
    fireEvent.change(screen.getByLabelText("Find asset"), { target: { value: "zzz" } });
    expect(await screen.findByText(/Nothing matches/)).toBeInTheDocument();
  });
});
