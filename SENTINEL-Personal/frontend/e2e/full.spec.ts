import { expect, test } from "@playwright/test";

test("sign in as dev and visit all enabled sidebar routes without console/5xx errors", async ({ page }) => {
  const consoleErrors: string[] = [];
  const serverErrors: string[] = [];
  let signedIn = false;
  page.on("console", (msg) => {
    // Before sign-in the app probes /api/auth/me and gets the expected 401; only count errors after that.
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
  await expect(navLinks.first()).toBeVisible();
  signedIn = true;
  const count = await navLinks.count();
  expect(count).toBeGreaterThan(10);
  for (let i = 0; i < count; i++) {
    const link = navLinks.nth(i);
    const label = (await link.innerText()).trim();
    await link.click();
    await expect(page.locator("main h1, main h2").first(), `heading on "${label}"`).toBeVisible();
    await expect(page.locator("main [data-skeleton]")).toHaveCount(0, { timeout: 5000 });
    const mainText = (await page.locator("main").innerText()).trim();
    const lines = mainText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length <= 2 && lines.some((l) => /^\w[\w &]+: \d+$/.test(l))) {
      throw new Error(`Bare count view detected on "${label}": ${mainText}`);
    }
    const richCount = await page
      .locator("main table, main canvas, main form, main input, main select, main [data-testid='empty-state'], main [role='tablist'], main a")
      .count();
    expect(richCount, `structured content or empty state on "${label}"`).toBeGreaterThan(0);
    await page.locator("main").evaluate((el) => {
      el.scrollTop = el.scrollHeight;
    });
    await expect(page.locator("header")).toBeInViewport();
  }

  expect(consoleErrors).toEqual([]);
  expect(serverErrors).toEqual([]);
});
