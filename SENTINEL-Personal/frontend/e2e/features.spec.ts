import { expect, test } from "@playwright/test";

test("Features page toggles Kubernetes view in sidebar", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Username").fill("dev");
  await page.getByLabel("Password").fill("dev");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("link", { name: "Kubernetes" })).toBeVisible();
  // Features moved under Settings (menu merge); the old /features link redirects there.
  await page.goto("/features");
  await expect(page).toHaveURL(/\/settings\?tab=features/);
  await expect(page.getByText("Features & Switches")).toBeVisible();

  await page.getByLabel("Reason for view kubernetes").fill("disabled for test");
  await page.getByLabel("Toggle view kubernetes").click();
  await expect(page.getByRole("link", { name: "Kubernetes" })).toHaveCount(0);

  await page.getByLabel("Toggle view kubernetes").click();
  await expect(page.getByRole("link", { name: "Kubernetes" })).toBeVisible();
});
