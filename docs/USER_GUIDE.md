# Hướng dẫn sử dụng

Dashboard đọc trực tiếp từ backend. Mọi con số và cảnh báo đều đến từ dataset đang chọn, không có dữ liệu viết sẵn trong giao diện. Cách cài đặt nằm trong [hướng dẫn cài đặt](INSTALLATION.md).

## Đăng nhập

Mở <http://127.0.0.1:8088>, nhập `API_ADMIN_TOKEN`. Phiên kéo dài 8 giờ. Token không được lưu trong trình duyệt. Chế độ đang chạy hiện ở cuối thanh bên trái, dataset và nguồn dữ liệu hiện ở thanh trên cùng.

## Từ log tới cảnh báo (Live Mode)

1. **Đưa dữ liệu vào.** Chép tệp CloudTrail `.json` hoặc `.json.gz` vào `private/inbox/<tên-dataset>/`. Tên thư mục là tên dataset, gồm chữ, số, dấu chấm, gạch ngang và gạch dưới. Với tệp lớn, chép bằng đuôi tạm rồi đổi tên khi xong. Để đọc từ AWS, xem [kết nối AWS](AWS_SETUP.md).
2. **Chờ xử lý nền.** Khoảng nửa phút sau, trang Tổng quan hiện số sự kiện và lần phát hiện gần nhất. Tệp gốc không bị sửa hay xóa. Chép lại cùng nội dung không tạo sự kiện hay cảnh báo trùng.
3. **Tạo hồ sơ nghiệp vụ.** Chọn role ở trang Hồ sơ nghiệp vụ, bấm "Tạo phiên bản mới" hoặc "Gợi ý từ dữ liệu quan sát", sửa lại rồi phê duyệt. Đặt "Hiệu lực từ" nếu muốn xét cả các sự kiện cũ.
4. **Dựng baseline.** Ở trang Hồ sơ hành vi, chọn một giai đoạn hoạt động bình thường, ít nhất 5 ngày. Chỉ đánh dấu "log đầy đủ" khi có căn cứ. Xem số sự kiện rồi duyệt.
5. **Xem cảnh báo.** Việc duyệt hồ sơ, duyệt baseline hoặc thêm log mới đều khiến dịch vụ nền phân tích lại.

Khi chưa có hồ sơ hoặc baseline, hệ thống chỉ báo "Chưa đủ dữ liệu", không kết luận.

| Nhãn dataset | Ý nghĩa |
| --- | --- |
| Synthetic, Simulated | Dữ liệu tự tạo hoặc mô phỏng. Có dải sọc vàng đen để ảnh chụp màn hình không bị hiểu nhầm |
| Nhập từ tệp | Import từ tệp, chưa xác minh nguồn gốc |
| AWS Live | Đọc từ AWS, chưa đối chiếu độc lập |
| AWS đã đối chiếu | Có tham chiếu kiểm chứng |

Hai chế độ dùng hai database riêng, nên dữ liệu Synthetic không bao giờ nằm chung danh sách với dữ liệu thật.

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

Nếu Tổng quan báo dịch vụ xử lý nền không phản hồi, xem [hướng dẫn vận hành](DEPLOYMENT.md#khi-có-sự-cố).

## Kịch bản trình diễn

Đặt `APP_MODE=demo` trong `.env` rồi chạy `docker compose up --build -d --wait`. Dataset `demo-synthetic` được tạo trong lần khởi động đầu tiên. Log và cấu hình là Synthetic, còn tín hiệu và cảnh báo do pipeline thật tạo ra. Kịch bản có ba role trong 24 ngày: `report-reader` đọc báo cáo mỗi đêm, `backup-writer` sao lưu bốn giờ một lần, `legacy-sync` chưa có hồ sơ. Ngày cuối có hoạt động lạ.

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
| Chưa có cảnh báo | Xem khung "Thu thập và xử lý" ở Tổng quan. Có thể cần duyệt hồ sơ hoặc baseline |
| Tệp trong inbox không được nhập | Kiểm tra đuôi tệp, tên thư mục và cột "Bị loại" ở Tổng quan |
| Cảnh báo đã thay đổi | Dữ liệu mới vừa được xử lý. Bấm "Thử lại" rồi thao tác lại |

## Kiểm thử trên trình duyệt

Cần stack đang chạy ở Demo Mode, và Edge hoặc Chrome trên máy. Ca kiểm thử có ghi vào dataset và cài đặt, nên dùng database riêng, không dùng dataset thật.

```sh
cd frontend
npm ci
API_ADMIN_TOKEN=<TOKEN> E2E_URL=http://127.0.0.1:8088 npm run e2e -- e2e/dashboard.spec.ts
```

Đổi trình duyệt bằng `E2E_BROWSER=chrome`, đổi dataset bằng `E2E_DATASET`.

## Dòng lệnh

Các lệnh dưới đây dùng khi cần thao tác thủ công. Thêm `--help` để xem tham số.

| Lệnh `docker compose run --rm collector ...` | Chức năng |
| --- | --- |
| `check-config` | Kiểm tra cấu hình, không gọi AWS |
| `cloudtrail-file /import/<TỆP> --dataset <TÊN>` | Nhập một tệp trong `private/cloudtrail/` |
| `profile-import /profiles/<TỆP> --dataset <TÊN>` | Nhập hồ sơ YAML hoặc JSON trong `private/profiles/` thành bản nháp. Xem [tệp mẫu](../backend/tests/fixtures/synthetic_profile.yaml) |
| `detect --dataset <TÊN>` | Chạy phát hiện ngay |
| `status`, `signals`, `alerts` với `--dataset <TÊN>` | Xem kết quả dạng JSON |

API có tài liệu tại <http://127.0.0.1:8000/docs>, dùng bearer token.
