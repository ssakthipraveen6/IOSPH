import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { EntityLink } from "./EntityLink";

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
});
