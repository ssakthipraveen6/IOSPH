import { expect, test } from "@playwright/test";

test("fix-actions, access-audit, network-edge and storage each render their own page", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").first()).toBeVisible();

  const expected: Array<[string, string]> = [
    ["/fix-actions", "Fix actions"],
    ["/access-audit", "Access & audit"],
    ["/network-edge", "Network edge (Avi)"],
    ["/storage", "Storage (NAS)"],
  ];

  const seen = new Set<string>();
  for (const [path, heading] of expected) {
    await page.goto(path);
    const h = page.locator("main h2").first();
    await expect(h).toHaveText(heading);
    seen.add((await h.innerText()).trim());
  }
  expect(seen.size).toBe(4);
});

test("demo mode renders demo apps and issues", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").first()).toBeVisible();

  await page.getByRole("button", { name: "DEMO" }).click();
  await expect(page.getByText(/Sample data \(stg_demo\)/i)).toBeVisible();
  await page.goto("/apps");
  await expect(page.locator("main a[href^='/apps/']").first()).toBeVisible();
});
