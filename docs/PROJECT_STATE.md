# Trạng thái dự án

## Phase 5 — Hoàn thành với dữ liệu Synthetic

- Đã có Detection Engine chạy trọn luồng từ sự kiện thô tới cảnh báo: tương quan, phân loại theo điều kiện, ưu tiên, sự cố, lịch sử xử lý và API. Thuật toán, sơ đồ, pseudocode và giới hạn nằm trong [Detection Engine](DETECTION.md), thiết kế ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-5).
- Phase 5 không gọi AWS và không tạo tài nguyên nào.
- Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm. Các điều kiện và tham số chưa được đánh giá trên dữ liệu thật.
- Chưa có phân quyền nhiều vai trò hay giao diện.

### Đã kiểm tra ngày 2026-12-25

- 438 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Ruff đạt.
- Bảy tình huống của phase đều cho kết quả kỳ vọng: hoạt động bình thường, quyền dư thừa chưa dùng, truy cập ngoài phạm vi thành công và bị từ chối, hành vi lạ nhưng đúng nghiệp vụ, nhiều dấu hiệu đồng thời, dữ liệu thiếu hoặc mâu thuẫn.
- Cũng đã kiểm thử: chạy lại không đổi kết quả, sự kiện đến muộn nâng mức và mở lại cảnh báo, cảnh báo mất căn cứ, tương quan thay đổi quyền, đổi trạng thái với revision cũ.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI.

## Kiểm chứng chỉ đọc trên sandbox (2026-12-25)

- Đạt: đăng nhập bằng aws login qua mount chỉ đọc, GetCallerIdentity, GetAccountAuthorizationDetails, DescribeInstances ở ap-southeast-1 và us-east-1. Dataset chụp được có trạng thái unknown vì chưa đối chiếu độc lập.
- Sandbox chỉ có 3 service-linked role, chưa có EC2, instance profile, inline policy hay boundary. Các phần đó và CloudTrail **chưa được kiểm chứng với dữ liệu thật**.

### Còn cần kiểm chứng

- Role EC2 thử nghiệm và CloudTrail data events. Cả hai cần chủ dự án duyệt kế hoạch và chi phí trước.
- Role chỉ đọc riêng theo [hướng dẫn kết nối](AWS_SETUP.md), thay cho quyền của sandbox-admin.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, tín hiệu sai workload và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile, và object key trong requestParameters có bị mã hóa URL hay không.

## Việc còn mở

- Phân quyền nhiều vai trò và thay token tĩnh trước khi mở API ra ngoài máy cục bộ. Chốt thời gian lưu dữ liệu.
- Lệnh detect đánh giá lại toàn bộ dataset mỗi lần. Đủ dùng cho lab, cần thu hẹp khi dữ liệu lớn.
- Chưa có lịch tự chạy detect sau khi thu thập.
- Dashboard thuộc Phase 6, lab và đánh giá thuộc Phase 7 theo [lộ trình](ROADMAP.md).

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [phân tích quyền](ANALYSIS.md), [baseline hành vi](BEHAVIOR.md), [nguồn dữ liệu](DATA_SOURCES.md), [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 6, chỉ bắt đầu theo yêu cầu mới.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
