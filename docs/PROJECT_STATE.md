# Trạng thái dự án

## Phase 1 — Hoàn thành nền tảng backend và database

- Đã có cấu hình, log JSON, xử lý lỗi, health check, 13 bảng PostgreSQL với migration 0001, repository theo dataset và tiếp nhận sự kiện thô có chống trùng. Chi tiết và khác biệt so với thiết kế nằm ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-1).
- Các bảng hồ sơ, hành vi, tín hiệu và cảnh báo mới chỉ là cấu trúc. Chưa có thuật toán phát hiện, chuẩn hóa sự kiện, thu thập AWS, xác thực hay giao diện. Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm.
- Fixture duy nhất là Synthetic, tại backend/tests/fixtures.

### Đã kiểm tra ngày 2026-12-25

- 75 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16: kết nối, migration từ database trống (lên, xuống, lên lại, không lệch model), tạo và đọc mọi loại bản ghi, đầu vào sai, chống trùng kể cả hai transaction đồng thời, health check và định dạng lỗi. Ruff đạt.
- Làm theo README từ bản sao sạch với volume trống: backend và database khởi động, /health/ready trả 200, trả 503 khi dừng database và tự hồi phục khi database chạy lại.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI.

## Việc còn mở

- Trước khi nhận log thật: loại token và khóa truy cập khỏi payload, chốt thời gian lưu và phương thức xác thực. API hiện chỉ nghe trên 127.0.0.1 và chưa cung cấp dữ liệu nghiệp vụ.
- Phase 2: liên kết role–instance theo thời gian, phiên STS, quy tắc gộp identity khi unique ID của IAM được biết sau.
- Phase 3: ràng buộc hồ sơ đã duyệt không chồng thời gian. Phase 4: lịch sử cảnh báo.
- Khung giao diện từng nằm trong lộ trình Phase 1 nhưng không thuộc yêu cầu đã giao. Cần chủ dự án xác nhận chuyển sang Phase 5.
- Ngưỡng baseline, selector và ngân sách lab chưa chốt.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 2, chỉ bắt đầu theo yêu cầu mới. Phase 2 chạy ngoại tuyến với dữ liệu Synthetic, không cần tài khoản AWS.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
