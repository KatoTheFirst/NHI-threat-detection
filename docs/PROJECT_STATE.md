# Trạng thái dự án

## Phase 2 — Hoàn thành ngoại tuyến, chưa kiểm chứng AWS thật

- Đã có bộ thu thập IAM và EC2, import CloudTrail từ tệp, thu thập CloudTrail từ S3, bộ chuẩn hóa sự kiện và lệnh xem tình trạng. Thiết kế nằm ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-2), nguồn từng trường ở [bảng nguồn dữ liệu](DATA_SOURCES.md).
- **Tích hợp live chưa được kiểm chứng.** Chưa có lệnh nào được gọi tới AWS vì chưa xác nhận profile nào là sandbox được phép. Các phản hồi AWS trong kiểm thử là Synthetic.
- Chưa có thuật toán phát hiện, phân tích quyền, xác thực hay giao diện. Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm.

### Đã kiểm tra ngày 2026-12-25

- 194 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Phần AWS dùng botocore Stubber, đối chiếu tham số và phản hồi với model API. Retry được thử qua HTTP với server cục bộ trả lỗi 503. Ruff đạt.
- Chạy từ bản clone sạch: migration tới 0002, import fixture Synthetic, import lại không tăng số sự kiện, lệnh AWS bị từ chối khi chưa bật.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI.

### Cần kiểm chứng trên sandbox

- Quyền tối thiểu trong [hướng dẫn kết nối](AWS_SETUP.md) có đủ hay không, và đăng nhập SSO qua mount chỉ đọc.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, workload_id luôn là Unknown và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile và các API cùng nhóm.
- Object key trong requestParameters có bị mã hóa URL hay không.

## Việc còn mở

- Chốt thời gian lưu và phương thức xác thực trước khi nhận log thật. Payload đã bỏ token và access key nhưng vẫn có IP, ARN, tên phiên và object key.
- Mỗi lần chụp inventory lưu lại toàn bộ policy và instance. Cần chính sách dọn dữ liệu nếu chạy dày.
- Phase 3: ràng buộc hồ sơ đã duyệt không chồng thời gian. Phase 4: lịch sử cảnh báo, đánh giá lại từ mốc earliest_inserted.
- Khung giao diện React chuyển sang Phase 5 theo xác nhận của chủ dự án.
- Ngưỡng baseline và ngân sách lab chưa chốt.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 3, chỉ bắt đầu theo yêu cầu mới.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
