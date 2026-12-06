import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test("C9: switch to DEMO env and visit all sidebar routes cleanly", async ({ page }) => {
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  let signedIn = false;

  page.on("console", (msg) => {
    if (signedIn && msg.type() === "error") consoleErrors.push(msg.text());
  });
  page.on("response", (resp) => {
    if (resp.status() >= 500) serverErrors.push(`${resp.status()} ${resp.url()}`);
  });

  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();

  const navLinks = page.locator("aside a");
  await expect(navLinks.nth(29)).toBeVisible({ timeout: 5000 });
  signedIn = true;

  const demoBtn = page.getByRole("button", { name: "DEMO" });
  await expect(demoBtn).toBeVisible();
  await demoBtn.click();
  await expect(page.getByText(/Sample data \(stg_demo\)/i)).toBeVisible();
  await expect(navLinks.nth(29)).toBeVisible({ timeout: 5000 });

  const outDir = path.join(process.cwd(), "test-results", "demo");
  fs.mkdirSync(outDir, { recursive: true });

  const count = await navLinks.count();
  expect(count).toBeGreaterThanOrEqual(30);

  for (let i = 0; i < count; i++) {
    const link = navLinks.nth(i);
    const label = (await link.innerText()).trim();
    const slug = label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || `view-${i}`;

    await link.click();
    await expect(page.locator("main h1, main h2").first(), `heading on "${label}"`).toBeVisible({ timeout: 3000 });
    await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 5000 });

    await page.screenshot({ path: path.join(outDir, `${slug}.png`) });
  }

  expect(consoleErrors).toEqual([]);
  expect(serverErrors).toEqual([]);
});

test("STG and DEMO env toggles isolate demo data in UI", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();

  const navLinks = page.locator("aside a");
  await expect(navLinks.nth(29)).toBeVisible({ timeout: 5000 });
  await expect(page.getByRole("button", { name: "DEMO", exact: true })).toBeEnabled();

  for (const [btnName, expectedEnv] of [
    ["PROD", "prod"],
    ["STG", "staging"],
  ] as const) {
    const btn = page.getByRole("button", { name: btnName, exact: true });
    if ((await btn.count()) === 0) continue;
    await btn.click();
    await expect(page.locator("main")).toHaveAttribute("data-env", expectedEnv);
    await expect(page.getByText(/Sample data \(stg_demo\)/i)).toHaveCount(0);

    for (const [route, heading] of [
      ["Applications", /Applications/i],
      ["Hosts", /Hosts/i],
    ] as const) {
      await page.locator("aside a", { hasText: route }).click();
      await expect(page.locator("main h1, main h2").first()).toHaveText(heading);
      await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 5000 });
      const text = await page.locator("main").innerText();
      expect(text).not.toContain("demo-");
      expect(text).not.toContain("198.51.100.");
    }
  }

  await page.getByRole("button", { name: "DEMO", exact: true }).click();
  await expect(page.locator("main")).toHaveAttribute("data-env", "stg_demo");
  await expect(page.getByText(/Sample data \(stg_demo\)/i)).toBeVisible();
  await page.locator("aside a", { hasText: "Applications" }).click();
  await expect(page.locator("main h1, main h2").first()).toHaveText(/Applications/i);
  await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 5000 });
  const demoText = await page.locator("main").innerText();
  expect(demoText).toContain("Demo Jenkins");
});

test("Plan 14 views show stg_demo data: readiness, At risk, services, traces", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").nth(29)).toBeVisible({ timeout: 5000 });
  await page.getByRole("button", { name: "DEMO", exact: true }).click();
  await expect(page.locator("main")).toHaveAttribute("data-env", "stg_demo");

  await page.goto("/readiness");
  await expect(page.locator("main")).toContainText(/Application traces/i);

  await page.goto("/correlation?tab=risks");
  await expect(page.locator("main")).toContainText("DEMO-CHG-103");

  await page.goto("/services");
  await expect(page.locator("main")).toContainText("demo-jenkins-controller");

  await page.goto("/traces?service=demo-artifactory");
  await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 10000 });
  const openBtn = page.locator("main").getByRole("button", { name: "Open", exact: true }).first();
  await expect(openBtn).toBeVisible({ timeout: 10000 });
  await openBtn.click();
  await expect(page).toHaveURL(/trace=/, { timeout: 10000 });
  await expect(page.getByTestId("span-bar").first()).toBeVisible({ timeout: 10000 });
});

test("Open issues and the Versions donuts show stg_demo data", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/username/i).fill("dev");
  await page.getByLabel(/password/i).fill("dev");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.locator("aside a").nth(29)).toBeVisible({ timeout: 5000 });
  await page.getByRole("button", { name: "DEMO", exact: true }).click();
  await expect(page.locator("main")).toHaveAttribute("data-env", "stg_demo");

  await page.goto("/issues");
  await expect(page.locator("main")).toContainText("DEMOJNK-412");
  await expect(page.getByTestId("issue-sync-errors")).toContainText("HTTP 401");

  await page.goto("/versions");
  await expect(page.getByTestId("version-charts")).toContainText("Operating systems");
  await expect(page.locator("main")).toContainText("Out of support");
});
