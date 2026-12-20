import { describe, expect, it } from "vitest";
import { knownCodes, labelFor, sentenceCase } from "./labels";

describe("labelFor", () => {
  it("covers the codes the API sends", () => {
    // Approval request states (approvals/requests.py, api/actions.py) and kinds.
    for (const s of ["pending", "approved", "rejected", "running", "done", "failed", "timed_out", "not_configured"]) {
      expect(knownCodes("approval_state")).toContain(s);
    }
    expect(labelFor("approval_state", "pending_manager")).toBe("Waiting for manager");
    expect(labelFor("request_kind", "fix_action")).toBe("Fix action");
    for (const r of ["viewer", "operator", "manager", "admin"]) expect(knownCodes("role")).toContain(r);
    // Problem and anomaly verdicts, fix verify results.
    for (const v of ["confirmed", "rejected", "real", "not_anomaly", "verified", "not_recovered"]) {
      expect(knownCodes("verdict")).toContain(v);
    }
    expect(labelFor("problem_role", "root")).toBe("Likely cause");
    // Health states, including C2 down kinds and the plan's later names.
    for (const s of ["healthy", "warning", "critical", "maintenance", "disabled", "no_data", "stale", "unreachable", "degraded", "unknown"]) {
      expect(knownCodes("status")).toContain(s);
    }
    expect(labelFor("change_state", "Implement")).toBe("In progress");
  });

  it("falls back to sentence case for an unknown code", () => {
    expect(labelFor("approval_state", "waiting_for_cab")).toBe("Waiting for cab");
    expect(sentenceCase("SLO")).toBe("SLO");
    expect(labelFor("role", "")).toBe("");
    expect(labelFor("role", null)).toBe("");
  });
});
