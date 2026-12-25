# Trạng thái dự án

## Phase 10 — Đã viết báo cáo, còn thiếu bằng chứng AWS

- Báo cáo Word và PDF nằm ngoài Git, trong thư mục private.
- Chưa có kết quả TC01 đến TC08 và ảnh AWS Console vì lab chưa chạy. Mọi kết quả phát hiện trong báo cáo là Synthetic.

## Phase 9 — Hoàn thành với dữ liệu Synthetic, sẵn sàng viết báo cáo

- Kiểm thử phần mềm đạt toàn bộ: xem [kết quả kiểm thử](TEST_RESULTS.md).
- Đã so sánh ba phương án trên kịch bản có nhãn viết trước: xem [kết quả thực nghiệm](EXPERIMENTAL_RESULTS.md). Phương án kết hợp có ích ở việc xếp ưu tiên và phát hiện sai workload, nhưng **không** giảm báo nhầm ở mức gắn cờ.
- Đã sửa hai lỗi do kiểm thử bảo mật tìm ra.
- Đã sửa cách bộ đo ghép bằng chứng của ca I03 và chạy lại toàn bộ. Kết quả từng lượt không đổi.
- **Phần AWS Live là Not Tested**, vì lab chưa được duyệt chi phí.
- Nguyên liệu cho báo cáo nằm trong [ghi chú báo cáo](REPORT_NOTES.md) và [danh mục bằng chứng](EVIDENCE_INDEX.md).

## Phase 8 — Lab đã sẵn sàng, chưa chạy

- Đã có template, script và tám ca kiểm thử. Thiết kế, chi phí, lịch chạy và phần chưa kiểm chứng nằm trong [lab thực nghiệm](LAB.md).
- **Chưa tạo tài nguyên AWS nào. Mọi ca TC01 đến TC08 là NOT_RUN.** Việc tạo tài nguyên chờ chủ dự án duyệt chi phí, khoảng 3,3 USD cho 7 ngày.
- Đã chạy trên sandbox ngày 2026-12-25, chỉ đọc: xác minh account, kiểm tra không có trail hay lab nào khác.
- 59 ca kiểm thử của script lab đạt, cfn-lint đạt.

## Phase 7 — Hoàn thành tích hợp, dùng trên máy cục bộ

Toàn bộ sản phẩm khởi động bằng `docker compose up --build -d --wait`. Một tệp CloudTrail thả vào inbox tự đi hết luồng tới cảnh báo trên dashboard. Thiết kế nằm ở [kiến trúc](ARCHITECTURE.md#đã-triển-khai-ở-phase-7).

## Chức năng đã hoạt động

Cột cuối cho biết chức năng đã được chạy với loại dữ liệu nào. "Synthetic" là dữ liệu tự tạo hoặc phản hồi AWS mô phỏng, không phải bằng chứng trên AWS thật.

| Chức năng | Đã chạy với |
| --- | --- |
| Chụp IAM role, trust policy, managed policy | AWS sandbox bằng lệnh thủ công, Synthetic |
| Gọi DescribeInstances nhiều Region | AWS sandbox, không có instance nào. Synthetic |
| Inline policy, boundary, instance profile, liên kết EC2 với role | Chỉ Synthetic |
| Nhập CloudTrail từ tệp và inbox, chống trùng, che bí mật | Chỉ Synthetic |
| Đọc CloudTrail từ S3, checkpoint, tệp đến muộn | Chỉ Synthetic |
| Thu thập AWS theo lịch, backoff, báo lỗi khi AWS không khả dụng | Chỉ Synthetic, và trường hợp thiếu AWS profile |
| Chuẩn hóa, liên kết role và phiên STS | Chỉ Synthetic |
| Phân tích quyền khai báo | Policy của 3 service-linked role trong sandbox, Synthetic |
| Hồ sơ nghiệp vụ, baseline, tính mới, tần suất | Chỉ Synthetic |
| Tương quan, phân loại, cảnh báo, sự cố, xử lý cảnh báo | Chỉ Synthetic |
| Phát hiện tự động khi có dữ liệu mới | Chỉ Synthetic |
| Dashboard, đăng nhập, cài đặt | Microsoft Edge |
| Demo Mode và AWS Live Mode tách database | Kiểm thử tích hợp |

Chưa có: phân quyền nhiều người dùng, HTTPS, tự xóa dữ liệu cũ, gửi thông báo ra ngoài. Tự động khắc phục nằm ngoài phạm vi MVP.

**Chưa có dữ liệu AWS-Verified hoặc kết quả thực nghiệm.** Các điều kiện và tham số phát hiện chưa được đánh giá trên dữ liệu thật.

## Đã kiểm tra ngày 2026-12-25

- **Tích hợp.** `scripts/integration_test.py --browser` đạt trên stack Compose thật: khởi động từ môi trường sạch, nhập log, tạo hồ sơ, dựng baseline, sinh cảnh báo, truy ngược tới bản ghi gốc, hiển thị trên trình duyệt, nhập lại không trùng, khởi động lại giữ nguyên dữ liệu, AWS không khả dụng, chuyển qua lại hai chế độ.
- **Backend.** 500 ca Pytest đạt trên PostgreSQL 17.12 và Python 3.12.16. Ruff đạt.
- **Giao diện.** 10 ca Vitest, 12 ca Playwright ở Demo Mode, TypeScript, ESLint và build đạt.
- **Vận hành.** Đã chạy thử sao lưu và phục hồi trên database demo. Dashboard vẫn dùng được sau khi backend khởi động lại với địa chỉ mới.
- Chỉ kiểm tra trên Docker Desktop cho Windows. Chưa có CI. Chưa thử Firefox, Safari, điện thoại thật.

## Kiểm chứng trên sandbox

Trong Phase 3 đã chạy bằng lệnh thủ công, chỉ đọc: GetCallerIdentity, GetAccountAuthorizationDetails và DescribeInstances ở ap-southeast-1 và us-east-1. Phase 7 không gọi AWS. Phase 8 chỉ gọi GetCallerIdentity, DescribeTrails và DescribeStacks. Dataset có trạng thái unknown vì chưa đối chiếu độc lập.

Còn cần kiểm chứng:

- **Dịch vụ aws-worker chưa từng chạy với AWS thật.** Mới chạy khi thiếu profile và với client mô phỏng.
- Role EC2 thử nghiệm và CloudTrail data events. Cả hai cần chủ dự án duyệt kế hoạch và chi phí trước.
- Role chỉ đọc riêng theo [hướng dẫn kết nối](AWS_SETUP.md), thay cho quyền của sandbox-admin.
- CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, tín hiệu sai workload và quy tắc R3 thiếu căn cứ.
- Vị trí instance ID trong sự kiện AssociateIamInstanceProfile, và object key trong requestParameters có bị mã hóa URL hay không.

## Việc còn mở

- Điều kiện để mở ra ngoài máy cục bộ nằm trong [hướng dẫn vận hành](DEPLOYMENT.md#phạm-vi-triển-khai).
- Chốt thời gian lưu dữ liệu trước khi thu thập log thật lâu dài.
- Mỗi lần phát hiện đánh giá lại cả dataset. Đủ dùng cho lab, cần thu hẹp khi dữ liệu lớn.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Hướng dẫn: [cài đặt](INSTALLATION.md), [vận hành](DEPLOYMENT.md), [sử dụng](USER_GUIDE.md), [kết nối AWS](AWS_SETUP.md). Khi liên quan, xem [phân tích quyền](ANALYSIS.md), [baseline hành vi](BEHAVIOR.md), [Detection Engine](DETECTION.md), [nguồn dữ liệu](DATA_SOURCES.md), [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md).

Việc tiếp theo là viết báo cáo. Nếu cần kết quả trên AWS, chạy lab của Phase 8 theo [lịch](LAB.md#lịch-chạy) sau khi được duyệt chi phí. Sau mỗi lần chạy, cập nhật bảng kết quả từ summary.md.

## Commit và push

Làm việc trực tiếp trên main của repository chính thức. Xem commit của từng phase bằng git log.
