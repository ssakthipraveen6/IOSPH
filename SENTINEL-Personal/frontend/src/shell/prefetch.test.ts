import { createElement } from "react";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NAV } from "./nav";
import { VIEW_PREFETCH } from "./prefetch";
import { AppsList } from "../views/apps/AppsList";
import { HostsList } from "../views/hosts/HostsList";
import { ProblemsView } from "../views/problems/ProblemsView";

describe("VIEW_PREFETCH", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("has an entry for every NAV id", () => {
    const ids = NAV.flatMap((g) => g.items.map((i) => i.id));
    for (const id of ids) {
      expect(VIEW_PREFETCH[id], `missing prefetch entry for ${id}`).toBeDefined();
      expect(typeof VIEW_PREFETCH[id].chunk).toBe("function");
      expect(Array.isArray(VIEW_PREFETCH[id].paths)).toBe(true);
    }
  });

  it("matches the API paths requested by AppsList, HostsList, and ProblemsView", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } })
    );

    const checks = [
      ["apps", AppsList],
      ["hosts", HostsList],
      ["problems", ProblemsView],
    ] as const;

    for (const [id, Comp] of checks) {
      fetchSpy.mockClear();
      render(createElement(MemoryRouter, null, createElement(Comp)));
      const requested = fetchSpy.mock.calls.map(([u]) => String(u));
      for (const expectedPath of VIEW_PREFETCH[id].paths) {
        expect(requested).toContain(expectedPath);
      }
    }
  });
});
