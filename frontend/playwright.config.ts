import { defineConfig } from "@playwright/test";

// Chạy trên stack Compose thật với dataset demo. Xem README để chuẩn bị.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  workers: 4,
  fullyParallel: true,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_URL ?? "http://127.0.0.1:8088",
    channel: process.env.E2E_BROWSER ?? "msedge",
    viewport: { width: 1360, height: 850 },
    locale: "vi-VN",
  },
});
