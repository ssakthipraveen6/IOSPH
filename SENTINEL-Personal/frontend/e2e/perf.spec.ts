import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

interface RouteTiming {
  label: string;
  href: string;
  headingMs: number;
  settledMs: number;
  revisitMs?: number;
}

test("B8: every route renders shell <= 300ms and settles <= 3000ms", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();

  const navLinks = page.locator("aside a");
  await expect(navLinks.nth(29)).toBeVisible({ timeout: 5000 });
  const count = await navLinks.count();
  expect(count).toBeGreaterThanOrEqual(30);

  // Give preloadAllChunks a brief moment so chunk downloads don't skew shell timing.
  await page.waitForTimeout(500);

  const timings: RouteTiming[] = [];
  for (let i = 0; i < count; i++) {
    const link = navLinks.nth(i);
    const label = (await link.innerText()).trim();
    const href = (await link.getAttribute("href")) ?? "";

    const t0 = performance.now();
    await link.click();
    await expect(page.locator("main h1, main h2").first(), `heading on "${label}"`).toBeVisible({ timeout: 2000 });
    const headingMs = Math.round(performance.now() - t0);

    await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 3000 });
    const settledMs = Math.round(performance.now() - t0);

    expect(headingMs, `shell heading for "${label}" (${href}) took ${headingMs}ms`).toBeLessThanOrEqual(300);
    expect(settledMs, `skeleton settle for "${label}" (${href}) took ${settledMs}ms`).toBeLessThanOrEqual(3000);
    timings.push({ label, href, headingMs, settledMs });
  }

  // Revisit first 5 routes from cache; expect <= 300ms with no skeleton.
  for (let i = 0; i < Math.min(5, count); i++) {
    const link = navLinks.nth(i);
    const t0 = performance.now();
    await link.evaluate((el) => (el as HTMLElement).click());
    await expect(page.locator("main h1, main h2").first()).toBeVisible({ timeout: 300 });
    await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 300 });
    timings[i].revisitMs = Math.round(performance.now() - t0);
    expect(timings[i].revisitMs!).toBeLessThanOrEqual(300);
  }

  const outDir = path.join(process.cwd(), "test-results");
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, "perf.json"), JSON.stringify({ timings }, null, 2));
});
