// Chỉ chạy từ scripts/integration_test.py, sau khi log đã đi hết pipeline ở Live Mode.
import { expect, test } from "@playwright/test";

const DATASET = process.env.E2E_LIVE_DATASET ?? "";
test.skip(!DATASET, "cần scripts/integration_test.py");

test("cảnh báo từ tệp vừa thả hiện trên dashboard và truy ngược được log gốc", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Token quản trị").fill(process.env.API_ADMIN_TOKEN ?? "");
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await page.goto(`/d/${DATASET}/overview`);
  await expect(page.getByText("Nhập từ tệp", { exact: true })).toBeVisible();
  await expect(page.getByText("AWS Live Mode")).toBeVisible();
  await page.getByRole("link", { name: "Cảnh báo cần xem" }).click();
  await page.getByRole("link", { name: "Nghi ngờ lạm dụng" }).first().click();
  await expect(page.getByRole("heading", { name: "Vì sao có cảnh báo này" })).toBeVisible();
  await page.getByRole("link", { name: "Xem log" }).first().click();
  await expect(page.getByText("CloudTrail từ tệp")).toBeVisible();
  await expect(page.locator("pre")).toContainText("DeleteObject");
});
