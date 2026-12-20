import { describe, expect, it } from "vitest";

const sources = import.meta.glob(["./**/*.tsx", "../shared/**/*.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("loading states (final plan F5 / W3)", () => {
  it("no view shows a bare 'Loading...' text; they use Skeleton or Tile", () => {
    const offenders: string[] = [];
    for (const [file, content] of Object.entries(sources)) {
      if (file.endsWith(".test.tsx")) continue;
      // Visible text only: >Loading…< or a "Loading xyz…" string literal.
      if (/>\s*Loading(\.\.\.|…)\s*</.test(content) || /["'`]Loading [^"'`]*(\.\.\.|…)["'`]/.test(content)) {
        offenders.push(file);
      }
    }
    expect(offenders).toEqual([]);
  });
});
