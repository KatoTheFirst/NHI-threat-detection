# Trạng thái dự án

## Phase 3 — Hoàn thành ngoại tuyến

- Đã có bộ phân tích quyền khai báo, quản lý hồ sơ nghiệp vụ, đối chiếu ngữ cảnh và sáu loại tín hiệu. Quy tắc và giới hạn nằm trong [phân tích quyền và ngữ cảnh](ANALYSIS.md), thiết kế ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-3).
- **Tích hợp AWS vẫn chưa được kiểm chứng.** Chủ dự án đã cho phép dùng profile sandbox-admin cho hai bước chỉ đọc: GetCallerIdentity và chụp inventory IAM, EC2 một lần. Ngày 2026-12-25, GetCallerIdentity báo phiên đăng nhập hết hạn và chưa được đăng nhập lại, nên bước chụp inventory chưa chạy.
- Mọi kết quả hiện có dùng dữ liệu Synthetic. Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm.
- Chưa có baseline hành vi, cảnh báo, phân quyền nhiều vai trò hay giao diện.

### Đã kiểm tra ngày 2026-12-25

- 319 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Ruff đạt.
- Các ca Phase 3 gồm thao tác trong và ngoài phạm vi, tài nguyên ngoài phạm vi, wildcard, explicit deny, boundary, Condition, policy không đọc được, hồ sơ chưa duyệt, ngữ cảnh thiếu dữ liệu, duyệt sai revision và đánh giá lại.
- Chạy từ bản clone sạch: migration tới 0003, import log và hồ sơ Synthetic, duyệt qua API, phân tích và xem tín hiệu.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI.

### Cần kiểm chứng trên sandbox

- Hai bước chỉ đọc nêu trên. Sau đó cần role chỉ đọc riêng theo [hướng dẫn kết nối](AWS_SETUP.md), không dùng lâu dài quyền của sandbox-admin.
- Bật CloudTrail data events có phát sinh chi phí và **chưa được duyệt**.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, UnmappedWorkload luôn là unknown và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile, và object key trong requestParameters có bị mã hóa URL hay không.
- Kết quả phân tích quyền so với kết quả API thật trên role thử nghiệm.

## Việc còn mở

- Phân quyền nhiều vai trò và thay token tĩnh trước khi mở API ra ngoài máy cục bộ. Chốt thời gian lưu dữ liệu.
- Phase 4: baseline hành vi, cảnh báo và lịch sử cảnh báo. Lệnh analyze đang đánh giá lại toàn bộ sự kiện mỗi lần, có thể thu hẹp bằng mốc earliest_inserted.
- Chưa gộp tín hiệu, nên role chưa có hồ sơ tạo InsufficientContext cho từng sự kiện.
- Khung giao diện React thuộc Phase 5. Ngưỡng baseline và ngân sách lab chưa chốt.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [nguồn](REFERENCES.md), [nguồn dữ liệu](DATA_SOURCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 4, chỉ bắt đầu theo yêu cầu mới.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
