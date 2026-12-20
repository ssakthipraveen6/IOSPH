import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DatabasesView } from "./databases/DatabasesView";
import { HostsList } from "./hosts/HostsList";
import { KubernetesView } from "./kubernetes/KubernetesView";
import { NetworkEdgeView } from "./network-edge/NetworkEdgeView";
import { StorageView } from "./storage/StorageView";

// Final plan F6 / V3: the tile frames show at once, before the data answers.
describe("tile frames while data is pending", () => {
  afterEach(() => vi.unstubAllGlobals());

  const pending = () => vi.stubGlobal("fetch", vi.fn().mockImplementation(() => new Promise(() => {})));

  it.each([
    ["Databases", DatabasesView],
    ["Kubernetes", KubernetesView],
    ["Network edge", NetworkEdgeView],
    ["Storage", StorageView],
  ])("%s renders KPI frames while loading", (_name, View) => {
    pending();
    render(
      <MemoryRouter>
        <View />
      </MemoryRouter>
    );
    expect(screen.getByTestId("kpi-skeleton")).toBeInTheDocument();
  });

  it("Hosts renders its stat tiles with skeletons while loading", () => {
    pending();
    const { container } = render(
      <MemoryRouter>
        <HostsList />
      </MemoryRouter>
    );
    expect(screen.getByText("Average CPU")).toBeInTheDocument();
    expect(container.querySelectorAll("[data-skeleton]").length).toBeGreaterThan(3);
  });
});
