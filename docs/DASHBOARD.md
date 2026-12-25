# Hướng dẫn dashboard

Dashboard đọc trực tiếp từ backend. Mọi con số và cảnh báo đều đến từ dataset đang chọn, không có dữ liệu viết sẵn trong giao diện.

## Phạm vi sử dụng

Phiên bản này chỉ dành cho **máy cục bộ**: dashboard ở `127.0.0.1:8088`, API ở `127.0.0.1:8000`. Có một vai trò quản trị duy nhất. Trước khi cho truy cập từ xa cần HTTPS, đặt `SESSION_COOKIE_SECURE=true`, tài khoản và phân quyền riêng cho từng người, giới hạn số lần đăng nhập sai và thêm tên miền vào `nginx.conf`.

## Bắt đầu

1. Đặt `API_ADMIN_TOKEN` trong `.env`, chạy `docker compose up --build -d --wait frontend`.
2. Mở <http://127.0.0.1:8088>, nhập token. Phiên kéo dài 8 giờ. Token không được lưu trong trình duyệt.
3. Chọn dataset ở thanh trên cùng.

| Nhãn dataset | Ý nghĩa |
| --- | --- |
| Synthetic, Simulated | Dữ liệu tự tạo hoặc mô phỏng. Có dải sọc vàng đen để ảnh chụp màn hình không bị hiểu nhầm |
| Nhập từ tệp | Import từ tệp, chưa xác minh nguồn gốc |
| AWS Live | Đọc từ AWS, chưa đối chiếu độc lập |
| AWS đã đối chiếu | Có tham chiếu kiểm chứng |

Mọi thời gian hiển thị theo UTC, trùng với CloudTrail.

## Các trang

| Trang | Dùng để |
| --- | --- |
| Tổng quan | Xem số danh tính, workload, cảnh báo, lịch sử sự kiện và trạng thái thu thập. Tự làm mới mỗi phút |
| Cảnh báo | Lọc và xem cảnh báo. Trang chi tiết nêu lý do, so hành vi thực tế với phạm vi kỳ vọng, liệt kê tín hiệu, giới hạn, khuyến nghị và sự kiện liên quan. "Xem log" mở bản ghi CloudTrail đã lưu |
| Danh tính | Tìm role theo ARN, xem workload, policy và lịch sử hoạt động |
| Hồ sơ nghiệp vụ | Tạo, sửa, duyệt hồ sơ. Quyền theo nghiệp vụ (expected) và quyền khai báo trong IAM (declared) nằm ở hai khung riêng |
| Hồ sơ hành vi | So baseline với hoạt động hiện tại, dựng và duyệt baseline |
| Cài đặt | Chế độ thu thập, tham số baseline, thông tin kết nối đã che |

Biểu đồ nào cũng có nút "Xem bảng số liệu". Dashboard không có ô nhập khóa AWS, và backend phục vụ nó không giữ credential AWS.

Dashboard không tự chạy thu thập hay phát hiện. Sau khi có dữ liệu mới, chạy `docker compose run --rm collector detect --dataset <TÊN>`.

## Kịch bản trình diễn

Tạo dữ liệu bằng `docker compose run --build --rm collector demo --dataset demo-synthetic`. Kịch bản có ba role trong 24 ngày: `report-reader` đọc báo cáo mỗi đêm, `backup-writer` sao lưu bốn giờ một lần, `legacy-sync` chưa có hồ sơ. Ngày gần nhất có hoạt động lạ.

1. **Tổng quan.** Chỉ ra nhãn Synthetic, cột sự kiện tăng vọt ở ngày cuối và `report-reader` có cảnh báo khẩn cấp.
2. **Cảnh báo khẩn cấp.** Giải thích vì sao bốn lệnh xóa được xếp là nghi ngờ lạm dụng: ngoài hồ sơ, đồng thời có dấu hiệu độc lập về nguồn và khối lượng. Đọc phần giới hạn để thấy đây chưa phải kết luận.
3. **Log gốc.** Mở một sự kiện để thấy bản ghi CloudTrail, với access key đã băm.
4. **So sánh.** Mở cảnh báo của `backup-writer`: yêu cầu bị từ chối nên chỉ ở mức thấp. Mở cảnh báo quyền dư thừa: đây là cấu hình, không phải hành vi.
5. **Hồ sơ nghiệp vụ của `report-reader`.** So hai khung expected và declared.
6. **Hồ sơ hành vi của `report-reader`.** Chỉ ra 45 yêu cầu lúc 14 giờ, khung giờ mà baseline luôn trống.
7. **`legacy-sync`.** Xem hồ sơ được gợi ý, điền mục đích và duyệt.
8. **Xử lý.** Chuyển cảnh báo sang "Đang xem xét", ghi lý do và xem lịch sử.

Khi trình bày, nói rõ đây là dữ liệu Synthetic và không phải kết quả thực nghiệm.

## Xử lý lỗi

| Hiện tượng | Cách xử lý |
| --- | --- |
| Không kết nối được backend, Backend chưa sẵn sàng | `docker compose ps`, xem `docker compose logs backend` |
| Dịch vụ chưa sẵn sàng khi đăng nhập | Chưa đặt `API_ADMIN_TOKEN`, hoặc chưa chạy lại Compose sau khi sửa `.env` |
| Chưa có cảnh báo | Chạy lệnh `detect` cho dataset |
| Cảnh báo đã thay đổi | Dữ liệu mới vừa được xử lý. Bấm "Thử lại" rồi thao tác lại |

## Kiểm thử trên trình duyệt

Cần stack đang chạy với dataset demo, và Edge hoặc Chrome trên máy. Ca kiểm thử có ghi vào dataset và cài đặt, nên dùng database riêng, không dùng dataset thật.

```sh
cd frontend
npm ci
API_ADMIN_TOKEN=<TOKEN> E2E_URL=http://127.0.0.1:8088 npm run e2e
```

Đổi trình duyệt bằng `E2E_BROWSER=chrome`, đổi dataset bằng `E2E_DATASET`.
