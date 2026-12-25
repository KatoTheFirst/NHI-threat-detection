# Trạng thái dự án

## Phase 4 — Hoàn thành với dữ liệu Synthetic

- Đã có baseline hành vi theo từng role và workload, phát hiện tính mới, phát hiện tần suất bằng Median/MAD và sáu tín hiệu. Thuật toán, pseudocode và giới hạn nằm trong [baseline hành vi](BEHAVIOR.md), thiết kế ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-4).
- Phase 4 không cần AWS nên không gọi AWS và không tạo tài nguyên nào.
- Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm. Các tham số thống kê chưa được hiệu chỉnh trên dữ liệu thật.
- Chưa có quản lý cảnh báo, phân quyền nhiều vai trò hay giao diện.

### Đã kiểm tra ngày 2026-12-25

- 375 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Ruff đạt.
- Fixture hành vi có chín ca gắn nhãn (ba bình thường, sáu khác thường) cho đúng tín hiệu kỳ vọng. Fixture do dự án tự viết nên đây không phải số đo hiệu quả phát hiện.
- Đã kiểm thử: dữ liệu ít, MAD bằng 0, công việc theo lịch, cuối tuần, mất log, sự kiện đến muộn, thay đổi hợp lệ, nhiều workload dùng chung role và nâng cấp database đang có dữ liệu.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI.

## Kiểm chứng chỉ đọc trên sandbox (2026-12-25)

- Đạt: đăng nhập bằng aws login qua mount chỉ đọc, GetCallerIdentity, GetAccountAuthorizationDetails, DescribeInstances ở ap-southeast-1 và us-east-1. Dataset chụp được có trạng thái unknown vì chưa đối chiếu độc lập.
- Sandbox chỉ có 3 service-linked role, chưa có EC2, instance profile, inline policy hay boundary. Các phần đó và CloudTrail **chưa được kiểm chứng với dữ liệu thật**.

### Còn cần kiểm chứng

- Role EC2 thử nghiệm và CloudTrail data events. Cả hai cần chủ dự án duyệt kế hoạch và chi phí trước.
- Role chỉ đọc riêng theo [hướng dẫn kết nối](AWS_SETUP.md), thay cho quyền của sandbox-admin.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, mọi baseline thuộc nhóm unresolved và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile, và object key trong requestParameters có bị mã hóa URL hay không.

## Việc còn mở

- **Alert Manager và quy tắc tương quan R5** có trong kiến trúc nhưng không thuộc yêu cầu Phase 3 và 4 đã giao. Cần chủ dự án xếp vào phase nào. Bảng alerts đã có cấu trúc, chưa có mã ghi vào.
- Phân quyền nhiều vai trò và thay token tĩnh trước khi mở API ra ngoài máy cục bộ. Chốt thời gian lưu dữ liệu.
- Lệnh analyze đánh giá lại toàn bộ dataset mỗi lần. Đủ dùng cho lab, có thể thu hẹp bằng mốc earliest_inserted khi dữ liệu lớn.
- Chưa gộp tín hiệu, nên một giá trị mới lặp lại sẽ tạo nhiều tín hiệu.
- Khung giao diện React thuộc Phase 5.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Cách chạy và kiểm thử nằm trong [README](../README.md). Xem [phân tích quyền](ANALYSIS.md), [nguồn dữ liệu](DATA_SOURCES.md), [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 5, chỉ bắt đầu theo yêu cầu mới.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
