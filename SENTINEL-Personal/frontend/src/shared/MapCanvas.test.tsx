import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MapCanvas, type MapLink, type MapNode } from "./MapCanvas";
import { linksToDraw, pathOf } from "./mapLinks";

const N = (id: string, kind: string, layer: string, status = "healthy", extra: Partial<MapNode> = {}): MapNode => ({
  id, kind, label: id, layer, status, ...extra,
});
const L = (src: string, dst: string, kind: string, source = "yaml"): MapLink => ({ src, dst, kind, source });

const nodes: MapNode[] = [
  N("app:j", "app", "component"),
  N("j/ctl", "component", "component", "critical"),
  N("j/db", "component", "data"),
  N("host:h1", "host", "hosts", "critical"),
  N("host:h2", "host", "hosts"),
  N("ip:10.0.0.9", "ip", "hosts"),
  N("shared/pg", "shared", "shared"),
  N("shared/ldap", "shared", "shared"),
  N("app:art", "app", "shared"),
];
const links: MapLink[] = [
  L("app:j", "j/ctl", "has"),
  L("app:j", "j/db", "has"),
  L("app:j", "shared/pg", "uses"),
  L("app:j", "shared/ldap", "uses"),
  L("app:j", "app:art", "depends_on"),
  L("app:j", "app:art", "depends_on_app"),
  L("j/ctl", "host:h1", "runs_on"),
  L("j/ctl", "host:h2", "runs_on"),
  L("j/ctl", "j/db", "depends_on"),
  L("j/db", "shared/pg", "depends_on"),
  L("host:h1", "host:h2", "connects_to", "probe"),
  L("host:h2", "ip:10.0.0.9", "connects_to", "probe"),
];

describe("A1 map lines", () => {
  it("drops app-to-part lines, duplicate app uses-lines and repeated pairs", () => {
    const keys = linksToDraw(nodes, links).map((d) => `${d.link.src}>${d.link.dst}`);
    expect(keys).not.toContain("app:j>j/ctl");
    expect(keys).not.toContain("app:j>j/db");
    expect(keys).not.toContain("app:j>shared/pg"); // a component already links to it
    expect(keys).toContain("app:j>shared/ldap"); // only the app uses it, so keep
    expect(keys.filter((k) => k === "app:j>app:art")).toHaveLength(1);
    expect(keys).toHaveLength(6);
  });

  it("hides host-to-host and host-to-IP lines until a host is selected", () => {
    const keys = linksToDraw(nodes, links).map((d) => `${d.link.src}>${d.link.dst}`);
    expect(keys).not.toContain("host:h1>host:h2");
    expect(keys).not.toContain("host:h2>ip:10.0.0.9");
    const sel = linksToDraw(nodes, links, "host:h2").map((d) => `${d.link.src}>${d.link.dst}`);
    expect(sel).toContain("host:h1>host:h2");
    expect(sel).toContain("host:h2>ip:10.0.0.9");
    expect(linksToDraw(nodes, links, null, true).map((d) => `${d.link.src}>${d.link.dst}`)).toContain("host:h1>host:h2");
  });

  it("keeps everything with showAll, and links of the selected box", () => {
    expect(linksToDraw(nodes, links, null, true)).toHaveLength(11);
    const sel = linksToDraw(nodes, links, "app:j").map((d) => `${d.link.src}>${d.link.dst}`);
    expect(sel).toContain("app:j>j/ctl");
  });

  it("marks a link red only when both ends are critical or on a problem", () => {
    const drawn = linksToDraw(nodes, links);
    const red = drawn.filter((d) => d.problem).map((d) => `${d.link.src}>${d.link.dst}`);
    expect(red).toEqual(["j/ctl>host:h1"]);
    const withProblem = nodes.map((n) => (n.id === "j/db" ? { ...n, problem: { id: "p1", role: "root" } } : n));
    const red2 = linksToDraw(withProblem, links).filter((d) => d.problem).map((d) => `${d.link.src}>${d.link.dst}`);
    expect(red2).toContain("j/ctl>j/db");
  });

  it("path of a box is what it needs plus what uses it directly", () => {
    const p = pathOf("j/db", linksToDraw(nodes, links));
    expect([...p].sort()).toEqual(["j/ctl", "j/db", "shared/pg"]);
  });

  it("renders red problem lines, a legend, and the show-all switch", () => {
    const { container } = render(<MapCanvas nodes={nodes} links={links} layers={["component", "hosts", "data", "shared"]} />);
    expect(container.querySelectorAll("path")).toHaveLength(6);
    expect(container.querySelectorAll('path[data-problem="true"]')).toHaveLength(1);
    expect(screen.getByText("Red = problem path (1)")).toBeTruthy();
    expect(screen.getByText("Show all lines (6 hidden)")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Show all lines"));
    expect(container.querySelectorAll("path")).toHaveLength(11);
  });

  it("clicking a box fades boxes off its path", () => {
    const { container, rerender } = render(<MapCanvas nodes={nodes} links={links} layers={["component", "hosts", "data", "shared"]} />);
    rerender(<MapCanvas nodes={nodes} links={links} layers={["component", "hosts", "data", "shared"]} selectedId="j/db" />);
    const faded = [...container.querySelectorAll("g[role=button]")].filter((g) => (g as HTMLElement).style.opacity === "0.28");
    expect(faded.map((g) => g.getAttribute("aria-label"))).toContain("host:h1 (critical)");
    expect(faded.map((g) => g.getAttribute("aria-label"))).not.toContain("shared/pg (healthy)");
  });
});
