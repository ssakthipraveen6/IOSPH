import { describe, expect, it } from "vitest";
import { resolveCssVars, svgMarkup } from "./exportSvg";

const vars: Record<string, string> = { "--crit": " #c62828", "--panel": "#fafafa", "--text": "#111" };
const lookup = (n: string) => vars[n] ?? "";

describe("map PNG export", () => {
  it("resolves CSS variables, nested fallbacks and unknown names", () => {
    expect(resolveCssVars('stroke="var(--crit)"', lookup)).toBe('stroke="#c62828"');
    expect(resolveCssVars("fill: var(--panel-solid, var(--panel))", lookup)).toBe("fill: #fafafa");
    expect(resolveCssVars("var(--nope, rgb(1, 2, 3))", lookup)).toBe("rgb(1, 2, 3)");
    expect(resolveCssVars("var(--nope)", lookup)).toBe("");
  });

  it("makes standalone SVG markup with a background and no CSS variables left", () => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "300");
    svg.setAttribute("height", "200");
    const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    r.setAttribute("stroke", "var(--crit)");
    r.setAttribute("fill", "var(--panel-solid, var(--panel))");
    svg.appendChild(r);
    const out = svgMarkup(svg, lookup, "#ffffff");
    expect(out).not.toContain("var(");
    expect(out).toContain('fill="#ffffff"');
    expect(out).toContain('stroke="#c62828"');
    expect(out).toContain('xmlns="http://www.w3.org/2000/svg"');
  });
});
