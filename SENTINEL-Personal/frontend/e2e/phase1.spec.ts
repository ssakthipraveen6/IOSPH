import { test, expect } from "@playwright/test";

test("Phase 1 end-to-end smoke", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Username").fill("dev");
  await page.getByLabel("Password").fill("dev");
  await page.getByRole("button", { name: "Sign in" }).click();

  const applications = page.getByRole("link", { name: "Applications", exact: true });
  await expect(applications).toBeVisible();
  await applications.click();
  await page.getByRole("link", { name: "CloudBees Jenkins" }).first().click();
  await expect(page.locator("main h2").first()).toHaveText("CloudBees Jenkins");
  await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 10000 });
  await page.locator("main button", { hasText: /^components$/i }).click();
  await page.getByRole("link", { name: "Logs", exact: true }).click();
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Run preflight check" }).click();
});
