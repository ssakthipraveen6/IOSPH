import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FixFollowUp } from "./ApprovalsView";

const base = { id: "r1", kind: "fix_action", requested_by: "op", state: "done", priority: null, risk: "low" };

describe("FixFollowUp", () => {
  it("shows the rollback note and a failed recovery check", () => {
    render(
      <FixFollowUp
        r={{ ...base, subject: { rollback: "Start the old service", verify: { state: "not_recovered", detail: "not recovered within 10 min" } } }}
      />,
    );
    expect(screen.getByText("If it goes wrong: Start the old service")).toBeTruthy();
    expect(screen.getByTestId("fix-verify").textContent).toBe("Did not recover after the fix (not recovered within 10 min)");
  });

  it("shows nothing for other requests or without verify/rollback", () => {
    const { container } = render(<FixFollowUp r={{ ...base, subject: {} }} />);
    expect(container.textContent).toBe("");
    const inc = render(<FixFollowUp r={{ ...base, kind: "incident", subject: { verify: { state: "verified" } } }} />);
    expect(inc.container.textContent).toBe("");
  });
});
