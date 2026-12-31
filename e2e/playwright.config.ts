import { defineConfig } from "@playwright/test";

const port = process.env.TARAQ_TEST_PORT ?? "8055";
const python = process.env.PYTHON ?? "python";

export default defineConfig({
  // One server and one clock are shared, so the tests take turns.
  workers: 1,
  timeout: 45_000,
  forbidOnly: !!process.env.CI,
  reporter: "list",
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  webServer: {
    command: `"${python}" server.py`,
    url: `http://127.0.0.1:${port}/health`,
    env: { ...(process.env as Record<string, string>), TARAQ_TEST_PORT: port },
    reuseExistingServer: false,
  },
});
