import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IssuesView } from "./IssuesView";

const issue = (over: Record<string, unknown>) => ({
  id: "x", app: "jenkins", source: "jira", key: "PLAT-1", title: "Heap", status: "To Do", priority: "High",
  priority_rank: 1, kind: "Bug", assignee: null, labels: [], url: "https://jira/browse/PLAT-1",
  updated_at: new Date().toISOString(), stale: false, ...over,
});

const body = {
  items: [
    issue({ id: "a", key: "PLAT-1", priority: "Highest", priority_rank: 0 }),
    issue({ id: "b", app: "github", source: "github", key: "corp/runners#3", title: "Runner stuck", priority: "P3", priority_rank: 3, assignee: "dev" }),
  ],
  summary: {
    total: 2, jira: 1, github: 1, urgent: 1, unassigned: 1, stale: 0,
    by_app: [
      { app: "jenkins", jira: 1, github: 0, total: 1, urgent: 1, unassigned: 1, stale: 0 },
      { app: "github", jira: 0, github: 1, total: 1, urgent: 0, unassigned: 0, stale: 0 },
    ],
  },
  sources: { jira: { configured: true, url: "https://jira" }, github: { configured: true, url: "https://ghe/api/v3" } },
  sync: [{ app: "github", source: "github", at: "2026-12-05T08:00:00Z", ok: false, count: 0, error: "GitHub (corp/runners) refused the token (HTTP 401)" }],
  stale_days: 30,
};

describe("IssuesView", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists open issues with counts, filters and failed reads", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify(body), { status: 200 }));
    render(
      <MemoryRouter>
        <IssuesView />
      </MemoryRouter>
    );
    expect(await screen.findByRole("link", { name: "PLAT-1" })).toHaveAttribute("href", "https://jira/browse/PLAT-1");
    expect(screen.getByTestId("issue-sync-errors")).toHaveTextContent("refused the token (HTTP 401)");
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("High priority and above"));
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.queryByText("Runner stuck")).toBeNull();
    fireEvent.click(screen.getByLabelText("High priority and above"));
    fireEvent.change(screen.getByLabelText("Search issues"), { target: { value: "runner" } });
    expect(screen.getByText("Runner stuck")).toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
  });

  it("says how to set it up when nothing is configured", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            ...body,
            items: [],
            summary: { ...body.summary, by_app: [] },
            sources: { jira: { configured: false, url: null }, github: { configured: false, url: null } },
            sync: [],
          }),
          { status: 200 }
        )
    );
    render(
      <MemoryRouter>
        <IssuesView />
      </MemoryRouter>
    );
    expect(await screen.findByText(/Jira and GitHub are not set up/)).toBeInTheDocument();
  });
});
