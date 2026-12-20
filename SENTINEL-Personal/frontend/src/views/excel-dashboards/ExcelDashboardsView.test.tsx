import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ExcelDashboardsView } from "./ExcelDashboardsView";

function makePayload(overrides: Record<string, unknown> = {}) {
  return {
    app: "jenkins",
    updated_at: "2026-12-03T10:00:00Z",
    error: null,
    warnings: [],
    charts: [
      {
        chart: "top-failed",
        title: "Most failed",
        type: "bar",
        unit: "builds",
        x: "job",
        y: ["failed"],
        sorted_by: "failed",
        sort_dir: "desc",
        top_n: 10,
        sortable: ["job", "failed", "passed"],
        labels: ["deploy-api", "build-ui"],
        series: [{ name: "failed", values: [12, 9] }],
        rows_total: 42,
        rows_shown: 10,
        warnings: [],
      },
    ],
    ...overrides,
  };
}

describe("ExcelDashboardsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lists apps and loads the first one", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(
          JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins", updated_at: null, charts: ["top-failed"], error: null }] }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Most failed")).toBeInTheDocument();
    expect(screen.getByText("deploy-api")).toBeInTheDocument();
  });

  it("changing Sort by refetches with sort_by and keeps it in the URL", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(
          JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins", updated_at: null, charts: ["top-failed"], error: null }] }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    await screen.findByText("Most failed");
    fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "failed" } });
    fireEvent.change(screen.getByLabelText("Show top"), { target: { value: "10" } });

    await waitFor(() => {
      const calls = fetchSpy.mock.calls.map(([u]) => String(u));
      expect(calls.some((u) => u.includes("sort_by=failed") && u.includes("sort_dir=desc") && u.includes("top_n=10"))).toBe(true);
    });
  });

  it('shows "Showing 10 of 42 rows"', async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Showing 10 of 42 rows, sorted by failed \(descending\)/)).toBeInTheDocument();
  });

  it("shows the file error banner but still renders charts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload({ error: "cannot read jenkins.xlsx" })), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByRole("status")).toHaveTextContent("cannot read jenkins.xlsx");
    expect(screen.getByText("Most failed")).toBeInTheDocument();
  });

  it("empty state names the folder doc", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ apps: [] }), { status: 200 }));

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText(/docs\/guides\/excel-dashboards\.md/)).toBeInTheDocument();
  });

  it("picks the component by type", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(
          JSON.stringify(
            makePayload({
              charts: [
                makePayload().charts[0],
                {
                  chart: "summary-stat",
                  title: "Latest",
                  type: "stat",
                  unit: "%",
                  x: "job",
                  y: ["pass_rate"],
                  sorted_by: null,
                  sort_dir: "desc",
                  top_n: null,
                  sortable: ["job", "pass_rate"],
                  labels: ["deploy-api"],
                  series: [{ name: "pass_rate", values: [98] }],
                  rows_total: 1,
                  rows_shown: 1,
                  warnings: [],
                },
              ],
            })
          ),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    const { container } = render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Most failed")).toBeInTheDocument();
    expect(container.querySelector("svg rect")).toBeInTheDocument();
    expect(screen.getAllByText("pass_rate").length).toBeGreaterThan(0);
    expect(screen.getByText("98%")).toBeInTheDocument();
  });
  describe("large file upload", () => {
    class FakeXhr {
      static last: FakeXhr | null = null;
      status = 0;
      responseText = "";
      method = "";
      url = "";
      headers: Record<string, string> = {};
      withCredentials = false;
      upload: { onprogress: ((ev: ProgressEvent) => void) | null } = { onprogress: null };
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      sent: unknown = null;
      constructor() {
        FakeXhr.last = this;
      }
      open(method: string, url: string) {
        this.method = method;
        this.url = url;
      }
      setRequestHeader(k: string, v: string) {
        this.headers[k] = v;
      }
      send(body: unknown) {
        this.sent = body;
      }
      respond(status: number, body: unknown) {
        this.status = status;
        this.responseText = JSON.stringify(body);
        this.onload?.();
      }
    }

    function mockApi(statusBody: Record<string, unknown>, maxMb = 500) {
      return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = String(input);
        if (url === "/api/bootstrap") {
          return new Response(JSON.stringify({ user: { username: "admin", role: "admin" } }), { status: 200 });
        }
        if (url === "/api/excel-dashboards") {
          return new Response(
            JSON.stringify({
              apps: [{ app: "jenkins", name: "Jenkins", updated_at: null, charts: ["top-failed"], error: null }],
              max_upload_mb: maxMb,
            }),
            { status: 200 }
          );
        }
        if (url.startsWith("/api/excel-dashboards/jenkins/status")) {
          return new Response(JSON.stringify(statusBody), { status: 200 });
        }
        if (url.startsWith("/api/excel-dashboards/jenkins")) {
          return new Response(JSON.stringify(makePayload()), { status: 200 });
        }
        return new Response("{}", { status: 404 });
      });
    }

    function pick(file: File) {
      const input = screen.getByLabelText("Upload Excel dashboard") as HTMLInputElement;
      fireEvent.change(input, { target: { files: [file] } });
    }

    it("refuses a file over the server limit without uploading", async () => {
      vi.stubGlobal("XMLHttpRequest", FakeXhr);
      FakeXhr.last = null;
      mockApi({ status: "ready" }, 1);
      render(
        <MemoryRouter>
          <ExcelDashboardsView />
        </MemoryRouter>
      );
      await screen.findAllByText("Most failed");
      const big = new File([new Uint8Array(2 * 1024 * 1024)], "jenkins.xlsx");
      pick(big);
      expect(await screen.findByText(/exceeds the 1 MB limit/)).toBeInTheDocument();
      expect(FakeXhr.last).toBeNull();
      vi.unstubAllGlobals();
    });

    it("streams the file, then polls status until the rows are ready", async () => {
      vi.stubGlobal("XMLHttpRequest", FakeXhr);
      const fetchSpy = mockApi({ app: "jenkins", status: "ready", progress_rows: 2000000, error: null });
      render(
        <MemoryRouter>
          <ExcelDashboardsView />
        </MemoryRouter>
      );
      await screen.findAllByText("Most failed");
      pick(new File(["x"], "jenkins.xlsx"));
      const xhr = FakeXhr.last!;
      expect(xhr.method).toBe("POST");
      expect(xhr.url).toBe("/api/excel-dashboards/upload?filename=jenkins.xlsx");
      expect(xhr.headers["Content-Type"]).toBe("application/octet-stream");
      xhr.respond(202, { ok: true, app: "jenkins", status: "processing" });
      expect(await screen.findByText(/2,000,000 rows ready/)).toBeInTheDocument();
      expect(fetchSpy.mock.calls.some(([u]) => String(u) === "/api/excel-dashboards/jenkins/status")).toBe(true);
      vi.unstubAllGlobals();
    });

    it("shows the processing error from the server", async () => {
      vi.stubGlobal("XMLHttpRequest", FakeXhr);
      mockApi({ app: "jenkins", status: "error", progress_rows: 0, error: "Invalid Excel workbook: over 5000000 rows (setting excel_max_rows)" });
      render(
        <MemoryRouter>
          <ExcelDashboardsView />
        </MemoryRouter>
      );
      await screen.findAllByText("Most failed");
      pick(new File(["x"], "jenkins.xlsx"));
      FakeXhr.last!.respond(202, { ok: true, app: "jenkins", status: "processing" });
      expect(await screen.findByText(/over 5000000 rows/)).toBeInTheDocument();
      vi.unstubAllGlobals();
    });

    it("shows the 413 message when the server refuses the size", async () => {
      vi.stubGlobal("XMLHttpRequest", FakeXhr);
      mockApi({ status: "ready" });
      render(
        <MemoryRouter>
          <ExcelDashboardsView />
        </MemoryRouter>
      );
      await screen.findAllByText("Most failed");
      pick(new File(["x"], "jenkins.xlsx"));
      FakeXhr.last!.respond(413, { detail: "Excel file is over 500 MB (setting excel_max_upload_mb)" });
      expect(await screen.findByText(/over 500 MB/)).toBeInTheDocument();
      vi.unstubAllGlobals();
    });
  });
});
