# Kết quả kiểm thử phần mềm

Chạy ngày 2026-12-25 trên Docker Desktop cho Windows, PostgreSQL 17.12, Python 3.12.16. Kết quả phát hiện nằm ở [kết quả thực nghiệm](EXPERIMENTAL_RESULTS.md).

## Tổng hợp

| Mã | Mục tiêu | Dữ liệu đầu vào | Kỳ vọng | Thực tế | Evidence | Kết quả | Nguồn |
| --- | --- | --- | --- | --- | --- | --- | --- |
| UT-01 | Backend: unit và integration | Fixture | Mọi ca đạt | 500 ca đạt | `docker compose run --build --rm test` | Passed | Synthetic |
| UT-02 | Giao diện: trạng thái tải, lỗi, biểu mẫu | API giả lập | Mọi ca đạt | 10 ca đạt | `npm test` | Passed | Synthetic |
| UT-03 | Script lab: chốt an toàn, cách chấm | Phản hồi AWS mô phỏng | Mọi ca đạt | 59 ca đạt, 2 ca bỏ qua vì đã kiểm ở ca khác | `lab-test` | Passed | Synthetic |
| UT-04 | Bộ đánh giá: công thức, tách dữ liệu | Kịch bản | Mọi ca đạt | 41 ca đạt | `pytest evaluation` | Passed | Synthetic |
| IT-01 | Toàn luồng từ môi trường sạch | Log tự sinh | Cảnh báo hiện trên dashboard, truy được log gốc | Đúng | `scripts/integration_test.py --browser` | Passed | Synthetic |
| IT-02 | Nhập lại cùng nội dung | Như trên | Không trùng sự kiện, cảnh báo | Đúng | Như trên | Passed | Synthetic |
| IT-03 | Khởi động lại toàn bộ và riêng backend | Như trên | Dữ liệu giữ nguyên | Đúng | Như trên | Passed | Synthetic |
| IT-04 | AWS không khả dụng | AWS profile trống | Báo lỗi, phần khác vẫn chạy | Mã ProfileNotFound, dữ liệu khác không đổi | Như trên | Passed | Lỗi thật, không có dữ liệu AWS |
| IT-05 | Tách Demo và Live | Cả hai chế độ | Không trộn dữ liệu | Đúng | Như trên | Passed | Synthetic |
| E2E-01 | 12 luồng người dùng, ba cỡ màn hình | Dataset demo | Mọi luồng đạt | 12 luồng đạt trên Microsoft Edge | `npm run e2e` | Passed | Synthetic |
| SEC-01 | Bảo mật ứng dụng | Đầu vào độc hại | Mọi ca đạt | 14 ca đạt sau khi sửa hai lỗi | `test_security.py`, thuộc UT-01 | Passed | Synthetic |
| SEC-02 | Bảo mật lúc chạy | Stack Compose | Mọi kiểm tra đạt | 14 kiểm tra đạt | [system.json](../evaluation/results/system.json) | Passed | Synthetic |
| SEC-03 | Thư viện có lỗ hổng đã biết | requirements, package-lock | Không có | Không tìm thấy | pip-audit, npm audit ngày 2026-12-25 | Passed | Không áp dụng |
| AWS-01 | Chụp IAM và EC2 | Sandbox | Đọc được role và policy | 3 role, 0 instance | [PROJECT_STATE](PROJECT_STATE.md), chạy trong Phase 3 | Passed | AWS sandbox, chưa đối chiếu độc lập |
| AWS-02 | Thu thập theo lịch, CloudTrail từ S3 | Lab | Sự kiện vào sản phẩm | Chưa chạy | Không có | Not Tested | Cần lab |
| TC01 đến TC08 | Tám ca lab | Lab | Xem [LAB.md](LAB.md) | Chưa chạy | Không có | Not Tested | Cần lab |

## Bảo mật lúc chạy

<!-- generated:security -->
| Kiểm tra trên stack đang chạy | Kết quả |
| --- | --- |
| Mọi cổng chỉ mở trên 127.0.0.1 | Passed |
| Container ứng dụng không chạy bằng root | Passed |
| Chỉ aws-worker thấy thư mục AWS | Passed |
| Mount của worker là chỉ đọc | Passed |
| Không container nào chạy đặc quyền | Passed |
| Dashboard có Content-Security-Policy chặt | Passed |
| Có X-Content-Type-Options | Passed |
| Không lộ phiên bản nginx | Passed |
| Từ chối tên miền lạ (DNS rebinding) | Passed |
| Không cho phép CORS | Passed |
| Yêu cầu quá lớn bị nginx chặn | Passed |
| API từ chối khi chưa đăng nhập | Passed |
| Không đọc được tệp ngoài thư mục web | Passed |
| Log không chứa bí mật | Passed |
<!-- /generated -->

Kiểm thử ứng dụng duyệt **mọi** thao tác trong OpenAPI để xác nhận cần đăng nhập, và mọi thao tác ghi bằng cookie cần header chống CSRF. Đây là kiểm thử của nhóm phát triển, không thay cho đánh giá độc lập.

## Độ trễ

<!-- generated:latency -->
| Đại lượng | Giá trị | Cách đo |
| --- | --- | --- |
| Từ lúc tệp log xuất hiện tới lúc cảnh báo đọc được qua API | trung vị 13,90 s, cao nhất 20,16 s | 8 vòng, worker quét mỗi 15 s |
| Từ lúc tiếp nhận sự kiện tới lúc phát hiện xong | trung vị 0,14 s | dataset 38 sự kiện |
| Một lượt phát hiện trên dataset lớn | 18,42 đến 28,77 s | 10081 đến 13936 sự kiện, 6 tiến trình song song |
| CloudTrail giao log tới S3 | Not Tested | Cần lab AWS |
<!-- /generated -->

Phần lớn thời gian chờ đến từ chu kỳ quét 15 giây và 5 giây đợi tệp ổn định, không phải từ Detection Engine. Tài liệu AWS nêu CloudTrail thường giao log sau trung bình khoảng 5 phút, nên trong thực tế độ trễ của CloudTrail sẽ chiếm phần lớn. Dự án chưa đo số này.

## Lỗi phát hiện và đã sửa

| Lỗi | Cách phát hiện | Sửa |
| --- | --- | --- |
| Ký tự NUL trong tham số truy vấn làm API trả 500 | `test_security.py` | Trả 422 |
| Ký tự Unicode không hợp lệ trong token đăng nhập làm API trả 500, không cần đăng nhập | `test_security.py` | Trả 401 |
| Bộ đánh giá tạo mỗi role một lần chụp cấu hình, khiến 18/20 ca cấu hình bị bỏ sót | Hai lần chạy cho kết quả khác nhau | Dùng một lần chụp chung. Lỗi của bộ đánh giá, không phải của sản phẩm. Nhãn và kịch bản không đổi |
| Bộ đánh giá tính bằng chứng thiếu danh tính (I03) chung cho cả nhóm chạy | Rà soát mã | Ghép theo eventID của từng lượt. Kết quả sau khi sửa vẫn là 10/10 |

Sau khi sửa, toàn bộ kiểm thử hồi quy đạt và kết quả so sánh của phần hoạt động không đổi.
