import { describe, expect, it } from "vitest";
import { prefixesAfterWrite } from "./client";

describe("prefixesAfterWrite (F1 refresh after writes)", () => {
  it("alert ack refreshes inbox, alerts and estate", () => {
    expect(prefixesAfterWrite("/api/inbox/a1/ack")).toEqual(["/api/inbox", "/api/alerts", "/api/estate", "/api/apps"]);
  });
  it("problem verdict refreshes problems and correlation", () => {
    expect(prefixesAfterWrite("/api/problems/p1/verdict")).toEqual(["/api/problems", "/api/correlation", "/api/estate"]);
  });
  it("approve refreshes approvals and actions; maintenance save refreshes changes", () => {
    expect(prefixesAfterWrite("/api/approvals/r1/approve")).toEqual(["/api/approvals", "/api/actions"]);
    expect(prefixesAfterWrite("/api/maintenance")).toContain("/api/changes");
  });
  it("other writes refresh their own area only", () => {
    expect(prefixesAfterWrite("/api/logs/saved?x=1")).toEqual(["/api/logs"]);
  });
});
