import type { AlertStatus, Mode, Outcome, Priority, Resolution } from "./api";
import { ApiError } from "./api";

export const CLASSIFICATIONS: Record<string, string> = {
  suspected_nhi_abuse: "Nghi ngờ lạm dụng",
  business_scope_violation: "Vi phạm phạm vi nghiệp vụ",
  attempted_scope_violation: "Yêu cầu ngoài phạm vi, không thành công",
  context_mismatch: "Ngữ cảnh không khớp",
  behavioral_anomaly: "Hành vi khác baseline",
  configuration_exposure: "Quyền khai báo dư thừa",
  insufficient_evidence: "Chưa đủ dữ liệu",
};
export const PRIORITIES: Record<Priority, string> = {
  critical: "Khẩn cấp",
  high: "Cao",
  medium: "Trung bình",
  low: "Thấp",
  info: "Thông tin",
};
export const STATUSES: Record<AlertStatus, string> = {
  open: "Mới",
  reviewing: "Đang xem xét",
  closed: "Đã đóng",
};
export const RESOLUTIONS: Record<Resolution, string> = {
  confirmed_abuse: "Xác nhận lạm dụng",
  legitimate: "Hoạt động hợp lệ",
  configuration_fixed: "Đã sửa cấu hình",
  inconclusive: "Không kết luận được",
};
export const OUTCOMES: Record<Outcome, string> = {
  succeeded: "Thành công",
  denied: "Bị từ chối",
  failed: "Lỗi khác",
  unknown: "Chưa rõ",
};
export const MODES: Record<Mode, { label: string; note: string }> = {
  synthetic: { label: "Synthetic", note: "Dữ liệu tự tạo để kiểm thử và trình diễn, không phải log AWS." },
  simulated: { label: "Simulated", note: "Đầu ra của mô phỏng, không phải log AWS." },
  aws_live: { label: "AWS Live", note: "Đọc từ AWS, chưa được đối chiếu độc lập." },
  verified: { label: "AWS đã đối chiếu", note: "Đã đối chiếu với bản ghi sandbox." },
  imported: { label: "Nhập từ tệp", note: "Nguồn gốc chưa được xác minh." },
};
export const PROFILE_STATUS = { draft: "Bản nháp", approved: "Đã duyệt", retired: "Hết hiệu lực" };
export const JOB_STATUS: Record<string, string> = {
  pending: "Đang chờ",
  running: "Đang chạy",
  succeeded: "Hoàn tất",
  partial: "Có phần lỗi",
  failed: "Thất bại",
};
export const JOB_SOURCES: Record<string, string> = {
  aws_inventory: "Cấu hình IAM và EC2 từ AWS",
  synthetic_inventory: "Cấu hình Synthetic",
  cloudtrail_s3: "CloudTrail từ S3",
  cloudtrail_file: "CloudTrail từ tệp",
};
export const APP_MODES = { live: "AWS Live Mode", demo: "Demo Mode" };
export const WORKERS: Record<string, string> = {
  processor: "Xử lý dữ liệu và phát hiện",
  collector: "Thu thập AWS theo lịch",
};
export const WORKER_STATES: Record<string, string> = {
  idle: "Đang chờ dữ liệu mới",
  running: "Đang xử lý",
  paused: "Tạm dừng, thu thập AWS đang tắt",
  error: "Có lỗi, đang thử lại",
};
export const COVERAGE: Record<string, string> = {
  complete: "Đầy đủ",
  partial: "Thiếu một phần",
  unknown: "Chưa rõ",
};
export const CONFIDENCE: Record<string, string> = { high: "Cao", medium: "Trung bình", low: "Thấp" };

const NOTES: Record<string, string> = {
  conditional: "Có điều kiện chưa đánh giá",
  not_resource: "Dùng NotResource",
  partial_overlap: "Chỉ giao một phần",
  policy_variable: "Có biến policy",
  deny_may_reduce: "Có thể bị Deny thu hẹp",
  boundary_not_readable: "Không đọc được boundary",
  no_policy_snapshot: "Chưa có bản chụp policy",
  document_not_readable: "Có policy không đọc được",
  no_workload_observed: "Chưa thấy workload nào dùng role",
  no_approved_profile: "Chưa có hồ sơ nghiệp vụ được duyệt",
  only_unapproved_profile: "Chỉ có hồ sơ chưa duyệt",
  no_approved_baseline: "Chưa có baseline được duyệt",
  only_unapproved_baseline: "Chỉ có baseline chưa duyệt",
  no_approved_network: "Hồ sơ chưa khai báo mạng",
  no_expected_workloads: "Hồ sơ chưa khai báo workload",
  no_events: "Chưa có sự kiện",
  no_workload_evidence: "Không có căn cứ để gán workload",
  session_name_only: "Chỉ có tên phiên giống instance ID",
  identity_unknown: "Không xác định được danh tính",
  unsupported_api: "API ngoài phạm vi hỗ trợ",
  resource_unknown: "Không rõ tài nguyên",
  too_few_events: "Quá ít sự kiện",
  too_few_days: "Quá ít ngày hoạt động",
  too_few_slot_samples: "Khung giờ có quá ít mẫu",
  too_many_values: "Quá nhiều giá trị khác nhau",
};
export const note = (code: string) => NOTES[code] ?? code;

export function describeError(error: unknown): { title: string; detail: string } {
  if (!(error instanceof ApiError)) return { title: "Có lỗi khi hiển thị", detail: String(error) };
  const suffix = error.requestId ? ` Mã yêu cầu: ${error.requestId}` : "";
  const texts: Record<number, [string, string]> = {
    0: ["Không kết nối được backend", "Kiểm tra dịch vụ backend đang chạy rồi thử lại."],
    401: ["Phiên đăng nhập đã hết hạn", "Đăng nhập lại để tiếp tục."],
    403: ["Không có quyền", error.message],
    404: ["Không tìm thấy", "Mục này không tồn tại hoặc đã bị thay thế."],
    409: ["Không thực hiện được", `${CONFLICTS[error.message] ?? error.message}`],
    422: ["Dữ liệu chưa hợp lệ", error.message === "Invalid request data" ? "Kiểm tra lại các trường đã nhập." : error.message],
    502: ["Backend chưa sẵn sàng", "Đợi vài giây rồi thử lại."],
    503: ["Dịch vụ chưa sẵn sàng", error.message],
  };
  const [title, detail] = texts[error.status] ?? ["Backend gặp lỗi", "Xem log backend để biết thêm."];
  return { title, detail: detail + suffix };
}

const CONFLICTS: Record<string, string> = {
  "The alert changed since it was loaded. Reload it": "Cảnh báo đã thay đổi. Tải lại để xem bản mới.",
  "The profile was changed by someone else. Reload it": "Hồ sơ đã bị sửa ở nơi khác. Tải lại để xem bản mới.",
  "Another approved profile covers this period": "Đã có hồ sơ được duyệt cho khoảng thời gian này. Chọn thay thế hồ sơ đang dùng.",
  "A purpose and at least one scope are required before approval": "Cần điền mục đích và ít nhất một phạm vi trước khi duyệt.",
  "Not enough data to suggest a profile": "Chưa đủ dữ liệu để gợi ý hồ sơ.",
  "The learning period has too little data": "Giai đoạn học có quá ít dữ liệu.",
  "Events in the learning period changed. Rebuild the baseline": "Dữ liệu giai đoạn học đã đổi. Dựng lại baseline.",
  "Another approved baseline covers this period": "Đã có baseline được duyệt. Chọn thay thế baseline đang dùng.",
  "No events for this identity in the learning period": "Không có sự kiện nào trong giai đoạn học.",
  "Settings were changed by someone else. Reload them": "Cài đặt đã bị sửa ở nơi khác. Tải lại để xem bản mới.",
};
