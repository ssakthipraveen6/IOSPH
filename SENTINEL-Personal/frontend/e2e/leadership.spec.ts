import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test("Leadership view: summary and shared-infra tabs load with stg_demo data", async ({ page }) => {
  const serverErrors: string[] = [];
  const consoleErrors: string[] = [];
  let signedIn = false;
  page.on("response", (resp) => {
    if (resp.status() >= 500) serverErrors.push(`${resp.status()} ${resp.url()}`);
  });
  page.on("console", (msg) => {
    if (signedIn && msg.type() === "error") consoleErrors.push(msg.text());
  });

  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").nth(29)).toBeVisible({ timeout: 5000 });
  signedIn = true;

  await page.getByRole("button", { name: "DEMO" }).click();
  await expect(page.getByText(/Sample data \(stg_demo\)/i)).toBeVisible();

  await page.locator("aside a", { hasText: "Leadership" }).click();
  await expect(page.getByRole("heading", { name: /Leadership: our DevOps tools/ })).toBeVisible();
  await expect(page.getByText("Tools with a passed DR / restore test")).toBeVisible();
  await expect(page.getByRole("region", { name: "DR and restore tests" })).toContainText("demo-jenkins");

  const outDir = path.join(process.cwd(), "test-results", "leadership");
  fs.mkdirSync(outDir, { recursive: true });
  await page.screenshot({ path: path.join(outDir, "summary.png"), fullPage: true });

  await page.getByRole("tab", { name: /Shared infra/ }).click();
  await expect(page.getByRole("heading", { name: "Not ours, but affects us" })).toBeVisible();
  await expect(page.getByTestId("shared-row-demo-nas-emea")).toBeVisible();
  await expect(page.getByText(/ServiceNow is not set up/)).toBeVisible();
  await page.screenshot({ path: path.join(outDir, "shared.png"), fullPage: true });

  await page.getByRole("button", { name: "12 months" }).click();
  await expect(page.getByText(/last 12 months/)).toBeVisible();

  expect(serverErrors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});
