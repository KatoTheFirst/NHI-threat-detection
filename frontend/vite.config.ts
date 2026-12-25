import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    // Cùng origin với API để cookie phiên hoạt động, giống nginx trong Compose.
    proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" },
  },
  test: { environment: "jsdom", include: ["src/**/*.test.tsx"], restoreMocks: true },
});
