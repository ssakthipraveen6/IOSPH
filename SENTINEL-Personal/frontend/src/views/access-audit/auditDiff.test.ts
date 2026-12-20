import { describe, expect, it } from "vitest";
import { extractAuditDiff } from "./auditDiff";

describe("extractAuditDiff", () => {
  it("returns empty list when detail has no before/after", () => {
    expect(extractAuditDiff(null)).toEqual([]);
    expect(extractAuditDiff({ component: "jenkins/url" })).toEqual([]);
  });

  it("returns only changed fields between before and after", () => {
    const diff = extractAuditDiff({
      before: { noise: false, owner: "ops" },
      after: { noise: true, owner: "ops" },
    });
    expect(diff).toEqual([{ field: "noise", before: false, after: true }]);
  });
});
