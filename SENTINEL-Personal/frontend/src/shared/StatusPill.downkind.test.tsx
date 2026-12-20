import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusPill } from "./StatusPill";

describe("StatusPill down kind (C2)", () => {
  it("names stale and unreachable but keeps the critical colour and state", () => {
    render(<StatusPill status="critical" downKind="stale" />);
    const pill = screen.getByText("Stale");
    expect(pill.getAttribute("data-status")).toBe("critical");
    expect(pill.getAttribute("title")).toContain("Counts as down");
    render(<StatusPill status="critical" downKind="unreachable" />);
    expect(screen.getByText("Unreachable")).toBeTruthy();
  });

  it("ignores down kind on other states and unknown kinds", () => {
    render(<StatusPill status="healthy" downKind="stale" />);
    expect(screen.getByText("Healthy")).toBeTruthy();
    render(<StatusPill status="critical" downKind="weird" />);
    expect(screen.getByText("Critical")).toBeTruthy();
  });
});
