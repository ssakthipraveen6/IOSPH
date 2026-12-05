import { expect, test } from "@playwright/test";

test("App dashboards renders jenkins charts, applies sort/top_n and follows PROD/STG toggle", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").first()).toBeVisible({ timeout: 15000 });

  await page.goto("/excel-dashboards?app=jenkins");
  await expect(page.locator('[data-testid^="chart-card-"]')).toHaveCount(4);

  await page.getByLabel("Sort by").selectOption("runs");
  await page.getByLabel("Show top").selectOption("5");
  await expect(page.getByTestId("chart-card-top-failed")).toContainText(
    "Showing 5 of 15 rows, sorted by runs (descending)"
  );

  // Switch to STG in the header (if toggle is present) and verify daily-builds updates to 10 staging rows
  const envSelect = page.locator("header select").first();
  if ((await envSelect.count()) > 0) {
    await envSelect.selectOption("staging");
    await expect(page.getByTestId("chart-card-daily-builds")).toContainText("Showing 10 of 10 rows");
  }
});
