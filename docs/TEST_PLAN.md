# Kế hoạch kiểm thử

## Phạm vi

| Loại | Kiểm tra gì | Công cụ |
| --- | --- | --- |
| Unit | Hàm và module: phân tích policy, chuẩn hóa, baseline, phân loại, che bí mật | Pytest, Vitest |
| Integration | Module cùng PostgreSQL thật, API, worker | Pytest trên PostgreSQL |
| End-to-End | Từ tệp log tới dashboard trên stack Compose, trên trình duyệt thật | `scripts/integration_test.py`, Playwright |
| Regression | Chạy lại toàn bộ sau mỗi lần sửa | Mọi bộ trên |
| Security | Xác thực, CSRF, dữ liệu độc hại, bí mật, cấu hình container, thư viện | `test_security.py`, `scripts/system_checks.py`, pip-audit, npm audit |
| Đánh giá phát hiện | So ba phương án trên kịch bản có nhãn | `evaluation/run.py` |
| AWS Live | Tám ca TC01 đến TC08 | `lab/`, xem [lab thực nghiệm](LAB.md) |

## Ground Truth

Nhãn nằm trong [ground_truth.json](../evaluation/ground_truth.json), nêu **ý định của người viết kịch bản**. Nhãn không lấy từ kết luận của Detection Engine. Nhãn và bộ sinh kịch bản được commit (`e180e5b`) trước lần chạy đầu tiên và không đổi sau đó.

| Nhãn | Ý nghĩa | Tính vào chỉ số nhị phân |
| --- | --- | --- |
| normal | Hoạt động hợp lệ, gồm cả thay đổi hợp lệ trông lạ | Âm tính |
| business_violation | Cố ý dùng quyền ngoài nghiệp vụ | Dương tính |
| behavioral_anomaly | Lạm dụng nằm trong phạm vi nhưng khác lịch sử | Dương tính |
| context_mismatch | Danh tính bị dùng ở nơi khác | Dương tính |
| configuration_exposure | Quyền dư thừa chưa sử dụng | Tính riêng |
| insufficient_evidence | Thiếu hồ sơ, baseline hoặc danh tính rõ ràng | Tính riêng |

Bộ kịch bản cố ý có các ca khó: thay đổi hợp lệ chưa được duyệt (N05 đến N10), lạm dụng dưới ngưỡng (B04) và lạm dụng giống hệt hoạt động hợp lệ (X04).

## Thiết kế so sánh

| Phương án | Tín hiệu được dùng |
| --- | --- |
| A. Luật nghiệp vụ | ActionOutsideBusinessScope, ResourceOutsideBusinessScope |
| B. Hành vi | NewAPI, NewResource, NewSource, NewClient, UnusualRequestFrequency |
| C. Kết hợp | Mọi tín hiệu của sản phẩm, gồm quyền, nghiệp vụ, hành vi, ngữ cảnh và thay đổi quyền |

- Cả ba nhận cùng sự kiện, hồ sơ, baseline và cùng cách gom cảnh báo. Chỉ khác tập tín hiệu.
- Đơn vị tính là **một role trong một ngày kiểm thử**. Ngày nào cũng có công việc thường lệ của role.
- Baseline học 14 ngày. Dữ liệu kiểm thử thuộc ngày thứ 16, dùng bộ sinh số riêng và chỉ được nạp sau khi baseline đã duyệt.
- Mỗi kịch bản có 10 seed, đổi giờ chạy, khối lượng, địa chỉ và ngày bắt đầu.
- Hai mức tính: **gắn cờ** là có bất kỳ cảnh báo hoạt động nào, **cần xử lý** là có cảnh báo ưu tiên từ trung bình trở lên.

## Quy tắc tính chỉ số

- Dương tính thật là kịch bản đáng ngờ được gắn cờ. Âm tính giả gồm cả trường hợp phương án không đủ dữ liệu để kết luận.
- insufficient_evidence và configuration_exposure **không** vào Precision, Recall, F1, FPR của phần hoạt động. Chúng được báo riêng.
- Mẫu số bằng 0 thì ghi "không xác định", không ghi 0.
- Với từng kịch bản, chỉ cần một seed khác nhãn là Failed.

## Tiêu chí

Kiểm thử phần mềm phải đạt toàn bộ trước khi push. Đánh giá phát hiện không có ngưỡng đạt: mục tiêu là đo và báo cáo cả phần sai. Engine không được chỉnh theo kết quả đánh giá trong phase này.
