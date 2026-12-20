import { describe, expect, it } from "vitest";

const viewSources = import.meta.glob("./**/*.tsx", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("no fake empty data props", () => {
  it("never passes metrics={{}} to a panel in views/", () => {
    const offenders: string[] = [];
    for (const [file, content] of Object.entries(viewSources)) {
      if (file.endsWith(".test.tsx")) continue;
      if (/metrics=\{\s*\{\s*\}\s*\}/.test(content)) {
        offenders.push(file);
      }
    }
    expect(offenders).toEqual([]);
  });
});
