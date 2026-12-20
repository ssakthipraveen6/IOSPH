import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { GLOSSARY } from "./glossary";
import { Term } from "./Term";

describe("Term", () => {
  it("explains a known term on hover", () => {
    render(<Term term="SPOF" />);
    const el = screen.getByText("SPOF");
    expect(el.tagName).toBe("ABBR");
    expect(el.getAttribute("title")).toBe(GLOSSARY.SPOF);
  });

  it("shows an unknown term as plain text", () => {
    render(<Term term="widget">Widget</Term>);
    expect(screen.getByText("Widget").tagName).not.toBe("ABBR");
  });

  it("has every term the plan lists", () => {
    for (const t of ["SPOF", "VIP", "PVC", "p95", "p99", "MTTR", "SLO", "burn rate", "blast radius", "runway"]) {
      expect(GLOSSARY[t]).toBeTruthy();
    }
  });
});

describe("termsIn", () => {
  it("finds terms in titles", async () => {
    const { termsIn, termHeadingProps } = await import("./glossary");
    expect(termsIn("Blast radius")).toContain("blast radius:");
    expect(termsIn("Capacity & runway")).toContain("runway:");
    expect(termsIn("Top PVCs")).toContain("PVC:");
    expect(termsIn("Availability against SLO per app")).toContain("SLO:");
    expect(termsIn("API p95 latency")).toContain("p95:");
    expect(termsIn("Applications")).toBeUndefined();
    expect(termsIn("SLOW disks")).toBeUndefined();
    expect(termHeadingProps("Servers")).toEqual({});
  });
});
