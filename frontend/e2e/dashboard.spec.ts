import { expect, type Page, test } from "@playwright/test";

const TOKEN = process.env.API_ADMIN_TOKEN ?? "";
const DATASET = process.env.E2E_DATASET ?? "demo-synthetic";
const SHOTS = process.env.E2E_SHOTS;

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("Token quản trị").fill(TOKEN);
  await page.getByRole("button", { name: "Đăng nhập" }).click();
  await expect(page.getByRole("heading", { name: "Tổng quan" })).toBeVisible();
}
const at = (path: string) => `/d/${DATASET}/${path}`;
const settled = (page: Page) => expect(page.getByText("Đang tải…")).toHaveCount(0);

test.beforeEach(async ({ page }) => {
  // Mọi lỗi JavaScript hoặc vi phạm CSP đều làm hỏng ca kiểm thử.
  page.on("pageerror", (error) => expect(error.message).toBe(""));
  page.on("console", (message) => {
    if (/Content Security Policy/.test(message.text())) expect(message.text()).toBe("");
  });
  await login(page);
});

test("từ tổng quan tới log gốc của một cảnh báo", async ({ page }) => {
  await expect(page.getByText("không phải log AWS")).toBeVisible();
  await expect(page.getByText("Không kết nối AWS.")).toBeVisible();
  await expect(page.getByText("Dịch vụ xử lý nền không phản hồi.")).toHaveCount(0);
  await page.goto(at("alerts?priority=critical"));
  await page.getByRole("link", { name: "Nghi ngờ lạm dụng" }).first().click();
  await expect(page.getByRole("heading", { name: "Vì sao có cảnh báo này" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Phạm vi được kỳ vọng" })).toBeVisible();
  await expect(page.getByText("không phải kết luận")).toBeVisible();
  await page.getByRole("link", { name: "Xem log" }).first().click();
  await expect(page.getByText('"eventName"')).toBeVisible();
  await expect(page.locator("pre")).toContainText("sha256:");
});

test("xử lý một cảnh báo và xem lịch sử", async ({ page }) => {
  await page.goto(at("alerts?classification=attempted_scope_violation"));
  await page.getByRole("link", { name: /không thành công/ }).first().click();
  const save = page.getByRole("button", { name: "Lưu trạng thái" });
  await expect(save).toBeDisabled();
  await page.getByLabel("Lý do").fill("Kiểm tra cấu hình backup-writer");
  await save.click();
  const history = page.locator(".timeline");
  await expect(history).toContainText("Kiểm tra cấu hình backup-writer");
  await page.getByLabel("Hành động").selectOption("open");
  await page.getByLabel("Lý do").fill("Trả lại để kiểm thử lặp");
  await save.click();
  await expect(history).toContainText("Trả lại để kiểm thử lặp");
});

test("tìm danh tính và xem chi tiết", async ({ page }) => {
  await page.goto(at("identities"));
  await page.getByLabel("Tìm theo ARN hoặc tên").fill("report");
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.getByRole("link", { name: "report-reader" }).click();
  await expect(page.getByText("instance/i-0000000000000a002")).toBeVisible();
  await page.getByText("Inline policy: report-reader-s3").click();
  await expect(page.locator("pre").first()).toContainText("s3:DeleteObject");
});

test("hồ sơ: tạo, sửa, báo lỗi, duyệt", async ({ page }) => {
  await page.goto(at("profiles"));
  await page.getByRole("link", { name: "legacy-sync" }).click();
  await expect(page.getByRole("heading", { name: "Quyền khai báo trong IAM" })).toBeVisible();
  await page.getByRole("button", { name: "Tạo phiên bản mới" }).click();
  await page.getByLabel("Mục đích nghiệp vụ").fill("Đồng bộ dữ liệu cũ");
  const bucket = page.getByLabel("Bucket", { exact: true }).first();
  await bucket.fill("INVALID_BUCKET");
  await page.getByRole("button", { name: "Lưu bản nháp" }).click();
  await expect(page.getByRole("alert")).toContainText("Dữ liệu chưa hợp lệ");
  await bucket.fill("synthetic-example-bucket");
  await page.getByLabel("Prefix, có dấu / ở cuối").first().fill("sync/");
  await page.getByRole("button", { name: "Lưu bản nháp" }).click();
  await expect(page.getByRole("button", { name: "Lưu bản nháp" })).toHaveCount(0);
  const draft = page.locator("details[open]").first();
  await expect(draft).toContainText("Đồng bộ dữ liệu cũ");
  await draft.getByRole("button", { name: "Phê duyệt" }).click();
  await draft.getByRole("button", { name: "Xác nhận duyệt" }).click();
  await expect(page.locator(".expected")).toContainText("Đồng bộ dữ liệu cũ");
});

test("hành vi: so baseline với hiện tại", async ({ page }) => {
  await page.goto(at("behavior"));
  await page.getByRole("link", { name: "report-reader" }).click();
  await expect(page.getByRole("cell", { name: /DeleteObject\s*Mới/ })).toBeVisible();
  await page.locator(".mark").nth(1).hover();
  await expect(page.locator(".tooltip")).toContainText("Baseline");
  await page.getByRole("button", { name: "Xem bảng số liệu" }).first().click();
  await expect(page.getByRole("cell", { name: "14:00" })).toBeVisible();
});

test("cài đặt lưu được và giới hạn giá trị", async ({ page }) => {
  await page.goto(at("settings"));
  const field = page.getByLabel(/^Số mẫu tối thiểu/);
  await field.fill("6");
  await page.getByRole("button", { name: "Lưu cài đặt" }).click();
  await expect(page.getByText(/Sửa gần nhất bởi/)).toBeVisible();
  await page.reload();
  await expect(field).toHaveValue("6");
  await page.getByRole("button", { name: "Dùng mặc định" }).click();
  await page.getByRole("button", { name: "Lưu cài đặt" }).click();
  await expect(field).toHaveValue("5");
});

test("mất backend thì báo lỗi, có lại thì tiếp tục", async ({ page }) => {
  await page.route("**/api/v1/alerts?**", (route) => route.abort());
  await page.goto(at("alerts"));
  await expect(page.getByRole("alert")).toContainText("Không kết nối được backend");
  await page.unroute("**/api/v1/alerts?**");
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.locator("tbody tr").first()).toBeVisible();
});

const PAGES = ["overview", "alerts", "identities", "profiles", "behavior", "settings"];
for (const [name, width] of [["phone", 390], ["tablet", 820], ["desktop", 1360]] as const) {
  test(`không tràn ngang ở ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    const paths = [...PAGES];
    for (const [list, link] of [
      ["alerts?priority=critical", "Nghi ngờ lạm dụng"],
      ["identities?q=report", "report-reader"],
      ["profiles?q=report", "report-reader"],
      ["behavior?q=report", "report-reader"],
    ] as const) {
      await page.goto(at(list));
      const href = await page.getByRole("link", { name: link }).first().getAttribute("href");
      paths.push(href!.replace(`/d/${DATASET}/`, ""));
    }
    for (const [index, path] of paths.entries()) {
      await page.goto(at(path));
      await expect(page.locator("main h1")).toBeVisible();
      await settled(page);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow, path).toBeLessThanOrEqual(0);
      if (SHOTS) {
        const label = path.split(/[/?]/)[0]! + (index >= PAGES.length ? "-detail" : "");
        await page.screenshot({ path: `${SHOTS}/${name}-${label}.png`, fullPage: true });
      }
    }
  });
}

test("giao diện tối", async ({ page }) => {
  await page.getByLabel("Giao diện").selectOption("dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/dark-overview.png`, fullPage: true });
});

test("đăng xuất kết thúc phiên", async ({ page }) => {
  await page.getByRole("button", { name: "Đăng xuất" }).click();
  await page.goto(at("overview"));
  await expect(page.getByLabel("Token quản trị")).toBeVisible();
});
