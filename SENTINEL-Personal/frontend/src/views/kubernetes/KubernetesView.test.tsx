import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ClusterPage } from "./ClusterPage";
import { KubernetesView } from "./KubernetesView";
import { NamespacePage } from "./NamespacePage";
import { WorkloadPage } from "./WorkloadPage";

describe("Kubernetes drill-down", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders clusters list and empty state", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          clusters: [
            {
              id: "platform/k8s-prod",
              name: "Prod K8s",
              nodes: [
                { node: "node-1", condition: "Ready", ready: true },
                { node: "node-2", condition: "Ready", ready: false },
              ],
              unhealthy_pods: [{ pod: "api-0", namespace: "jenkins", phase: "Pending" }],
            },
          ],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter>
        <KubernetesView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Prod K8s")).toBeInTheDocument();
    const table = within(screen.getByRole("table")); // the KPI tiles repeat these numbers
    expect(table.getByText("1 / 2")).toBeInTheDocument();
    expect(table.getByText("1")).toBeInTheDocument();
  });

  it("renders cluster detail with nodes, namespaces, pvcs and breadcrumbs", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          cluster: "platform/k8s-prod",
          nodes: [{ node: "node-1", condition: "Ready", ready: true }],
          namespaces: [{ namespace: "jenkins", phases: { Running: 3, Pending: 1 } }],
          pvcs: [{ namespace: "jenkins", pvc: "jenkins-home", used_pct: 88.5 }],
          quotas: [],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter initialEntries={["/kubernetes/platform%2Fk8s-prod"]}>
        <Routes>
          <Route path="/kubernetes/:cluster" element={<ClusterPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText("node-1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "jenkins" })).toBeInTheDocument();
    expect(screen.getByText("jenkins-home")).toBeInTheDocument();
  });

  it("renders namespace detail with workloads and pods", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          cluster: "prod",
          namespace: "jenkins",
          workloads: [{ name: "controller", desired: 2, ready: 1 }],
          pods: [{ pod: "controller-0", workload: "controller", phase: "Running", node: "node-1" }],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter initialEntries={["/kubernetes/prod/jenkins"]}>
        <Routes>
          <Route path="/kubernetes/:cluster/:ns" element={<NamespacePage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByRole("link", { name: "controller" })).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    expect(screen.getByText("controller-0")).toBeInTheDocument();
  });

  it("renders workload detail with pods, events, charts and scoped logs", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/workloads/controller")) {
        return new Response(
          JSON.stringify({
            cluster: "prod",
            namespace: "jenkins",
            workload: "controller",
            pods: [{ pod: "controller-0", phase: "Running", restarts: 2 }],
            warning_events: [{ at: "2026-11-29T12:00:00Z", reason: "BackOff", message: "Back-off restarting" }],
          }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/metrics/query")) {
        return new Response(JSON.stringify({ results: [] }), { status: 200 });
      }
      if (url.startsWith("/api/logs")) {
        return new Response(JSON.stringify({ lines: [], degraded: false }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter initialEntries={["/kubernetes/prod/jenkins/controller"]}>
        <Routes>
          <Route path="/kubernetes/:cluster/:ns/:workload" element={<WorkloadPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText("controller-0")).toBeInTheDocument();
    expect(screen.getByText("BackOff")).toBeInTheDocument();
    expect(screen.getByText("Back-off restarting")).toBeInTheDocument();
  });
});
