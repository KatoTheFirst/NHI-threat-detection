import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { App } from "./App";

type Reply = { status?: number; body?: unknown } | "down" | "hang";
let replies: Record<string, Reply>;
let calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[];

const DATASET = { name: "demo", mode: "synthetic", created_at: "2026-01-01T00:00:00Z" };
const COLLECTION = {
  app_mode: "live",
  processing: { workers: [], last_run: null, pending: false },
  aws_enabled_in_env: false,
  aws_active: false,
  aws_connected_at: null,
  jobs: [],
  checkpoints: [],
};
const OVERVIEW = {
  dataset: DATASET,
  identities: 0,
  service_linked_identities: 0,
  workloads: 0,
  workloads_linked: 0,
  events: 0,
  last_event_at: null,
  last_updated_at: null,
  alerts_by_status: { open: 0, reviewing: 0, closed: 0 },
  open_alerts_by_class: {},
  open_alerts_by_priority: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
  event_days: [],
  identities_with_alerts: [],
  collection: COLLECTION,
};

beforeEach(() => {
  calls = [];
  replies = {
    "GET /auth/session": { body: { actor: "local-admin" } },
    "GET /datasets": { body: [DATASET] },
    "GET /overview": { body: OVERVIEW },
    "GET /identities": { body: { items: [], next_cursor: null } },
    "GET /alerts": { body: { items: [], next_cursor: null } },
  };
  vi.stubGlobal("scrollTo", vi.fn(async () => undefined)); // giống trình duyệt mới
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace("/api/v1", "");
    calls.push({
      method: init.method!,
      path,
      body: init.body ? JSON.parse(init.body as string) : undefined,
      headers: init.headers as Record<string, string>,
    });
    const reply = replies[`${init.method} ${path.split("?")[0]}`];
    if (reply === "down") throw new TypeError("Failed to fetch");
    if (reply === "hang") return new Promise(() => undefined);
    const { status = 200, body } = reply ?? { status: 404, body: { code: "not_found", message: "" } };
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
});
afterEach(cleanup);

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );

test("đăng nhập sai báo lỗi, đăng nhập đúng không lưu token", async () => {
  replies["GET /auth/session"] = { status: 401, body: { code: "unauthenticated", message: "x" } };
  replies["POST /auth/login"] = { status: 401, body: { code: "unauthenticated", message: "x" } };
  open("/");
  await userEvent.type(await screen.findByLabelText("Token quản trị"), "secret-token");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Token không đúng");

  replies["POST /auth/login"] = { body: { actor: "local-admin" } };
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect(await screen.findByRole("heading", { name: "Tổng quan" })).toBeTruthy();
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("secret-token");
});

test("backend dừng: báo lỗi và thử lại được", async () => {
  replies["GET /auth/session"] = "down";
  open("/");
  expect((await screen.findByRole("alert")).textContent).toContain("Không kết nối được backend");
  replies["GET /auth/session"] = { body: { actor: "local-admin" } };
  await userEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  expect(await screen.findByRole("heading", { name: "Tổng quan" })).toBeTruthy();
});

test("chưa có dataset thì hướng dẫn, không hiện số liệu", async () => {
  replies["GET /datasets"] = { body: [] };
  open("/");
  expect(await screen.findByText("Chưa có dữ liệu")).toBeTruthy();
  expect(screen.queryByText("Danh tính được giám sát")).toBeNull();
});

test("tổng quan rỗng nói rõ chưa kết nối AWS và nhãn Synthetic", async () => {
  open("/d/demo/overview");
  expect(await screen.findByText("Dataset này chưa kết nối AWS.")).toBeTruthy();
  expect(screen.getByText("Synthetic")).toBeTruthy();
  expect(screen.getByText("Dịch vụ xử lý nền không phản hồi.")).toBeTruthy();
  expect(screen.getByText("Chưa có sự kiện nào")).toBeTruthy();
  expect(screen.getByText(/không chứng minh hệ thống an toàn/)).toBeTruthy();
});

test("đang tải và lỗi máy chủ có trạng thái riêng", async () => {
  replies["GET /overview"] = "hang";
  const view = open("/d/demo/overview");
  expect((await screen.findByRole("status")).textContent).toContain("Đang tải");
  view.unmount();
  replies["GET /overview"] = {
    status: 503,
    body: { code: "service_unavailable", message: "db", request_id: "req-1" },
  };
  open("/d/demo/overview");
  expect((await screen.findByRole("alert")).textContent).toContain("Mã yêu cầu: req-1");
});

test("phiên hết hạn giữa chừng thì về trang đăng nhập", async () => {
  replies["GET /alerts"] = { status: 401, body: { code: "unauthenticated", message: "x" } };
  open("/d/demo/alerts");
  expect(await screen.findByLabelText("Token quản trị")).toBeTruthy();
});

test("bộ lọc cảnh báo được gửi tới API", async () => {
  open("/d/demo/alerts");
  await screen.findByText("Chưa có cảnh báo");
  await userEvent.selectOptions(screen.getByLabelText("Loại"), "suspected_nhi_abuse");
  await waitFor(() =>
    expect(calls.at(-1)?.path).toBe("/alerts?dataset=demo&classification=suspected_nhi_abuse&order=priority"),
  );
  expect(await screen.findByText("Không có cảnh báo khớp bộ lọc")).toBeTruthy();
});

const ALERT = {
  id: "a1",
  incident_id: null,
  identity_id: "i1",
  title: "Thao tác thành công ngoài phạm vi nghiệp vụ",
  classification: "business_scope_violation",
  priority: "medium",
  confidence: "high",
  status: "open",
  resolution: null,
  is_current: true,
  revision: 3,
  event_count: 0,
  first_event_at: "2026-01-27T01:05:00Z",
  last_event_at: "2026-01-27T01:05:00Z",
  limitations: [{ code: "x", detail: "Giới hạn A" }],
  recommendations: ["Hỏi chủ nghiệp vụ"],
  signals: [],
  reason_details: {},
  evidence: {
    classification_reason: { code: "facet_scope", detail: "AWS đã cho phép thao tác." },
    priority_reason: { code: "p", detail: "Chỉ có thao tác đọc." },
    identity: { id: "i1", arn: "arn:aws:iam::111122223333:role/<img src=x>", name: "reader" },
    actual: {
      events: 0,
      apis: [],
      iam_actions: [],
      outcomes: {},
      resources: [],
      sources: [],
      clients: [],
      data_sources: [],
    },
    expected: { business_profiles: [], baselines: [] },
    signals: [],
    correlation: { session_known: false, signals: [], permission_changes: [] },
    dataset: { name: "demo", data_status: "synthetic" },
    policy_versions: [],
  },
};

test("chuyển trang trong ứng dụng không gây lỗi", async () => {
  open("/d/demo/overview");
  await userEvent.click(await screen.findByRole("link", { name: "Cảnh báo" }));
  expect(await screen.findByRole("heading", { name: "Cảnh báo" })).toBeTruthy();
});

test("đóng cảnh báo cần kết luận, gửi revision và báo xung đột", async () => {
  replies["GET /alerts/a1"] = { body: ALERT };
  replies["GET /alerts/a1/history"] = { body: [] };
  replies["PATCH /alerts/a1"] = {
    status: 409,
    body: { code: "conflict", message: "The alert changed since it was loaded. Reload it" },
  };
  const view = open("/d/demo/alerts/a1");
  expect(await screen.findByText("AWS đã cho phép thao tác.")).toBeTruthy();
  expect(screen.getByText("Giới hạn A")).toBeTruthy();
  expect(view.container.querySelector('img[src="x"]')).toBeNull(); // nội dung log không thành HTML

  await userEvent.selectOptions(screen.getByLabelText("Hành động"), "closed");
  await userEvent.selectOptions(screen.getByLabelText("Kết luận"), "legitimate");
  await userEvent.type(screen.getByLabelText("Lý do"), "Đã hỏi");
  await userEvent.click(screen.getByRole("button", { name: "Lưu trạng thái" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Cảnh báo đã thay đổi");
  const sent = calls.find((call) => call.method === "PATCH")!;
  expect(sent.body).toEqual({ status: "closed", reason: "Đã hỏi", revision: 3, resolution: "legitimate" });
  expect(sent.headers["X-NHI-Request"]).toBe("1");
});

test("cài đặt không có ô nhập khóa AWS", async () => {
  const baseline = {
    min_events: 30, min_active_days: 5, min_slot_samples: 5,
    z_threshold: 3.5, min_excess: 5, stale_after_days: 90,
  };
  replies["GET /settings"] = {
    body: {
      app_mode: "live", problems: ["API: thiếu"], collection_mode: "aws", aws_enabled_in_env: false, aws_active: false, baseline,
      baseline_defaults: baseline, revision: 1, updated_by: null, updated_at: null,
      connection: { account: "********3333", regions: [], cloudtrail_bucket_configured: false, organization_trail: false },
    },
  };
  replies["GET /collection"] = { body: COLLECTION };
  const view = open("/d/demo/settings");
  expect(await screen.findByText("********3333")).toBeTruthy();
  expect(screen.getByText("API: thiếu")).toBeTruthy();
  const main = within(view.container.querySelector("main")!);
  expect(main.queryByLabelText(/key|khóa|secret/i)).toBeNull();
  expect(view.container.querySelector('input[type="password"], input[type="text"]')).toBeNull();
});
