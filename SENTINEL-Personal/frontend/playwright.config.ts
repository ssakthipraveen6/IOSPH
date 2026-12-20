import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

// Works on Windows dev machines and Linux CI. Override with SENTINEL_PYTHON if the venv lives elsewhere.
const python =
  process.env.SENTINEL_PYTHON ??
  (process.platform === "win32"
    ? path.join("..", "backend", ".venv", "Scripts", "python.exe")
    : path.join("..", "backend", ".venv", "bin", "python"));

const dbFile = path.join(os.tmpdir(), "sentinel-e2e.db").replace(/\\/g, "/");
const apiPort = process.env.PW_API_PORT ?? "8000";
const uiPort = process.env.PW_UI_PORT ?? "5173";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["junit", { outputFile: "test-results/e2e-junit.xml" }]] : "list",
  projects: [
    { name: "default", testIgnore: /prod-readonly\.spec\.ts/ },
    { name: "prod", testMatch: /prod-readonly\.spec\.ts/ },
  ],
  use: {
    baseURL: `http://localhost:${uiPort}`,
    trace: "off",
  },
  webServer: [
    {
      // Seed the stg_demo sample data first (changes, issues, problems...): the demo specs read it.
      // The database is a throw-away SQLite file in the temp folder, never a real one.
      command: `"${python}" -m sentinel.cli demo seed --reset && "${python}" -m uvicorn sentinel.main:create_app --factory --host 127.0.0.1 --port ${apiPort}`,
      cwd: ".",
      url: `http://127.0.0.1:${apiPort}/api/health`,
      reuseExistingServer: !process.env.CI && !process.env.PW_API_PORT,
      timeout: 60000,
      env: {
        SENTINEL_ENVIRONMENT: "staging",
        SENTINEL_DIRECTORY: "fake",
        SENTINEL_SECRET_PROVIDER: "env",
        SENTINEL_INVENTORY_DIR: "../fixtures/inventory-example",
        SENTINEL_DEMO_ENV: "true",
        SENTINEL_DEMO_INVENTORY_DIR: "../fixtures/inventory-demo",
        SENTINEL_UI_MAX_PHASE: "3",
        SENTINEL_VICTORIA_URL: "http://127.0.0.1:8428",
        SENTINEL_VICTORIA_URLS: '["http://127.0.0.1:8428"]',
        SENTINEL_CLICKHOUSE_URLS: '["http://127.0.0.1:8123"]',
        SENTINEL_STORE_CONNECT_TIMEOUT_S: "0.2",
        SENTINEL_DATABASE_URL: `sqlite:///${dbFile}`,
      },
    },
    {
      command: `npm run dev -- --port ${uiPort} --strictPort --bypass-lock`,
      url: `http://localhost:${uiPort}`,
      reuseExistingServer: !process.env.CI && !process.env.PW_UI_PORT,
      timeout: 60000,
      env: {
        VITE_API_URL: `http://127.0.0.1:${apiPort}`,
      },
    },
  ],
});
