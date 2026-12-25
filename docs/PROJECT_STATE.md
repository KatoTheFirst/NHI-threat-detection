# Trạng thái dự án

## Phase 6 — Hoàn thành, dùng trên máy cục bộ

- Đã có dashboard React gọi API thật: tổng quan, danh tính, cảnh báo, hồ sơ nghiệp vụ, hồ sơ hành vi, cài đặt và xem log gốc. Cách dùng và kịch bản trình diễn nằm trong [hướng dẫn dashboard](DASHBOARD.md), thiết kế ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-6).
- Lệnh demo tạo dataset Synthetic chạy qua pipeline thật. Giao diện luôn hiện nhãn nguồn dữ liệu.
- Phase 6 không gọi AWS và không tạo tài nguyên nào.
- Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm. Các điều kiện và tham số chưa được đánh giá trên dữ liệu thật.

### Đã kiểm tra ngày 2026-12-25

- Backend: 457 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Ruff đạt.
- Giao diện: 10 ca Vitest, 12 ca Playwright trên Microsoft Edge với stack Compose thật, TypeScript, ESLint và build đạt.
- Luồng đã kiểm thử trên trình duyệt: từ tổng quan tới log gốc, xử lý cảnh báo, tạo và duyệt hồ sơ, xem baseline, đổi cài đặt, mất kết nối backend, đăng xuất. Mười trang không tràn ngang ở 390, 820 và 1360 px.
- Chưa kiểm thử trên Firefox, Safari, điện thoại thật và trình đọc màn hình. Chưa có CI.

## Kiểm chứng chỉ đọc trên sandbox (2026-12-25)

- Đạt: đăng nhập bằng aws login qua mount chỉ đọc, GetCallerIdentity, GetAccountAuthorizationDetails, DescribeInstances ở ap-southeast-1 và us-east-1. Dataset chụp được có trạng thái unknown vì chưa đối chiếu độc lập.
- Sandbox chỉ có 3 service-linked role, chưa có EC2, instance profile, inline policy hay boundary. Các phần đó và CloudTrail **chưa được kiểm chứng với dữ liệu thật**.

### Còn cần kiểm chứng

- Role EC2 thử nghiệm và CloudTrail data events. Cả hai cần chủ dự án duyệt kế hoạch và chi phí trước.
- Role chỉ đọc riêng theo [hướng dẫn kết nối](AWS_SETUP.md), thay cho quyền của sandbox-admin.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, tín hiệu sai workload và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile, và object key trong requestParameters có bị mã hóa URL hay không.

## Việc còn mở

- HTTPS, phân quyền nhiều người dùng và giới hạn đăng nhập sai trước khi mở dashboard ra ngoài máy cục bộ. Chốt thời gian lưu dữ liệu.
- Lệnh detect đánh giá lại toàn bộ dataset mỗi lần. Đủ dùng cho lab, cần thu hẹp khi dữ liệu lớn.
- Chưa có lịch tự chạy detect sau khi thu thập.
- Lab và đánh giá thuộc Phase 7 theo [lộ trình](ROADMAP.md).

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [phân tích quyền](ANALYSIS.md), [baseline hành vi](BEHAVIOR.md), [Detection Engine](DETECTION.md), [nguồn dữ liệu](DATA_SOURCES.md), [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 7, chỉ bắt đầu theo yêu cầu mới.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
