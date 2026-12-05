import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ViewFrame } from "./ViewFrame";

describe("ViewFrame", () => {
  it("renders title, actions and children", () => {
    render(
      <ViewFrame title="Clusters" actions={<button type="button">Refresh</button>}>
        <div>Body content</div>
      </ViewFrame>
    );
    expect(screen.getByRole("heading", { name: "Clusters" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
    expect(screen.getByText("Body content")).toBeInTheDocument();
  });

  it("renders error banner and does not stay on loading", () => {
    render(
      <ViewFrame title="Clusters" loading={false} error="HTTP 500">
        <div>Body</div>
      </ViewFrame>
    );
    expect(screen.getByRole("alert")).toHaveTextContent("HTTP 500");
    expect(screen.queryByText("Loading…")).not.toBeInTheDocument();
  });

  it("renders degraded banner naming the store", () => {
    render(
      <ViewFrame title="Metrics" degraded degradedWhat="metrics store">
        <div>Partial</div>
      </ViewFrame>
    );
    expect(screen.getByRole("status")).toHaveTextContent("The metrics store is not answering");
    expect(screen.getByText("Partial")).toBeInTheDocument();
  });
});
