import { expect, test } from "@playwright/test";

test("production read-only health and login screen", async ({ page }) => {
  const base = process.env.SENTINEL_PROD_URL ?? "http://127.0.0.1:5173";
  const live = await page.request.get(`${base}/livez`);
  expect(live.status()).toBe(200);
  await page.goto(base);
  await expect(page.locator("body")).toBeVisible();
});
