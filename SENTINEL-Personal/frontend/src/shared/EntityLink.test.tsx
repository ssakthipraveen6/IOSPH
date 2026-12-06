import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { EntityLink, nodePath } from "./EntityLink";

describe("EntityLink", () => {
  it("builds the four entity paths", () => {
    render(
      <MemoryRouter>
        <EntityLink kind="app" id="jenkins" />
        <EntityLink kind="component" id="jenkins/db" />
        <EntityLink kind="host" id="jnk-ctl-01" />
        <EntityLink kind="database" id="jenkins-db" />
      </MemoryRouter>
    );
    expect(screen.getByText("jenkins").closest("a")).toHaveAttribute("href", "/apps/jenkins");
    expect(screen.getByText("jenkins/db").closest("a")).toHaveAttribute("href", "/apps/jenkins/db");
    expect(screen.getByText("jnk-ctl-01").closest("a")).toHaveAttribute("href", "/hosts/jnk-ctl-01");
    expect(screen.getByText("jenkins-db").closest("a")).toHaveAttribute("href", "/databases/jenkins-db");
  });

  it("maps dependency-map node ids via nodePath", () => {
    expect(nodePath("app:jenkins")).toBe("/apps/jenkins");
    expect(nodePath("jenkins/vip")).toBe("/apps/jenkins/vip");
    expect(nodePath("group:jenkins/agents")).toBe("/hosts?app=jenkins&group=pool");
    expect(nodePath("host:jnk-01")).toBe("/hosts/jnk-01");
    expect(nodePath("avi:jnk-vs")).toBe("/network-edge?vs=jnk-vs");
    expect(nodePath("nas:/vol/jnk")).toBe("/storage?export=%2Fvol%2Fjnk");
    expect(nodePath("shared/nas-01")).toBe("/dependencies?node=shared%2Fnas-01");
    expect(nodePath("k8s:prod-eks/payments")).toBe("/kubernetes/prod-eks/payments");
    expect(nodePath("ip:10.0.0.1")).toBeNull();
    expect(nodePath("unknown:xyz")).toBeNull();
  });
});
