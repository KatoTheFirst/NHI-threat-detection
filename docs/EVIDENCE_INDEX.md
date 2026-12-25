# Danh mục bằng chứng

## Có trong repository

| Mã | Tệp | Nội dung | Nguồn | Tạo lại bằng |
| --- | --- | --- | --- | --- |
| E-01 | [ground_truth.json](../evaluation/ground_truth.json) | Nhãn của 36 kịch bản, commit trước lần chạy đầu | Synthetic | Không, viết tay |
| E-02 | [comparison.json](../evaluation/results/comparison.json) | Kết quả từng lượt của ba phương án | Synthetic | `docker compose -f compose.yaml -f evaluation/compose.yaml run --build --rm evaluate python run.py --seeds 10` |
| E-03 | [system.json](../evaluation/results/system.json) | Kiểm tra bảo mật lúc chạy, độ trễ | Synthetic | `python scripts/system_checks.py` |
| E-04 | [images/](images/) | Ảnh chụp dashboard thật ở Demo Mode, chụp bằng Playwright | Synthetic | `E2E_SHOTS=<thư mục> npm run e2e -- e2e/dashboard.spec.ts` |
| E-05 | Lịch sử Git | Thứ tự: nhãn `e180e5b`, sửa bộ đánh giá `27f7faa`, kết quả cuối | | `git log --stat -- evaluation` |

Bảng trong tài liệu được sinh từ E-02 và E-03 bằng `python evaluation/tables.py`. Thêm `--check` để xác nhận bảng khớp với tệp kết quả.

E-02 lặp lại được: hai lần chạy với cách chia tiến trình khác nhau cho cùng kết quả từng lượt. E-03 phụ thuộc máy nên số độ trễ sẽ khác.

## Chỉ nằm trên máy chủ dự án

| Mã | Nội dung | Lý do không đưa lên Git |
| --- | --- | --- |
| P-01 | Dataset `sandbox` trong database cục bộ: 3 service-linked role, 0 instance | Có account ID |

## Chưa có

| Mã | Nội dung | Cần gì |
| --- | --- | --- |
| L-01 | Bằng chứng TC01 đến TC08: cấu hình, CloudTrail, cảnh báo | Duyệt chi phí và chạy [lab](LAB.md) |
| L-02 | Ảnh AWS Console | Như trên, theo danh sách trong [LAB.md](LAB.md#ảnh-cần-chụp) |
| L-03 | Độ trễ CloudTrail giao log | Như trên |
