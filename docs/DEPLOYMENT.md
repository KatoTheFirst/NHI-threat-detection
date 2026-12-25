# Hướng dẫn vận hành

## Phạm vi triển khai

Phiên bản này dành cho **một máy cục bộ và một người quản trị**. Mọi cổng chỉ mở trên `127.0.0.1`. Không mở ra mạng ngoài. Trước khi làm vậy cần có HTTPS với `SESSION_COOKIE_SECURE=true`, tài khoản và phân quyền riêng cho từng người, giới hạn số lần đăng nhập sai, tên miền trong `frontend/nginx.conf`, và quyết định về thời gian lưu dữ liệu.

## Các dịch vụ

| Dịch vụ | Việc làm | Credential AWS |
| --- | --- | --- |
| db | PostgreSQL, dữ liệu nằm trong volume `db-data` | Không |
| migrate | Chuẩn bị database rồi thoát | Không |
| backend | API tại 127.0.0.1:8000 | Không |
| worker | Nhập tệp trong inbox, chạy phát hiện | Không |
| frontend | Dashboard tại 127.0.0.1:8088 | Không |
| aws-worker | Đọc AWS theo lịch, chỉ chạy với `--profile aws` | Đọc `~/.aws` qua mount chỉ đọc |

## Khởi động và dừng

| Việc | Lệnh |
| --- | --- |
| Khởi động | `docker compose up --build -d --wait` |
| Khởi động kèm thu thập AWS | `docker compose --profile aws up --build -d --wait` |
| Dừng, giữ dữ liệu | `docker compose --profile aws down` |
| Xem trạng thái | `docker compose ps` |

Có thể đặt `COMPOSE_PROFILES=aws` trong `.env` để không phải ghi `--profile aws` mỗi lần. Các dịch vụ tự chạy lại khi Docker khởi động, trừ khi bạn đã dừng chúng.

## Đổi chế độ

Sửa `APP_MODE` trong `.env` rồi chạy lại lệnh khởi động. Mỗi chế độ có database riêng (`nhi` và `nhi_demo`), nên đổi qua lại không mất và không trộn dữ liệu. Dashboard chỉ thấy dữ liệu của chế độ đang chạy.

## Cập nhật phiên bản

1. Sao lưu database.
2. `git pull`.
3. `docker compose up --build -d --wait`. Dịch vụ `migrate` tự nâng cấp schema của chế độ đang chạy. Chế độ kia được nâng cấp khi bạn chuyển sang nó.

`/health/ready` trả 503 nếu schema không đúng phiên bản mã nguồn.

## Sao lưu và phục hồi

Bản sao lưu chứa ARN, IP và tên object, nên lưu ở nơi an toàn, không đưa lên Git. Đổi `nhi` thành `nhi_demo` cho Demo Mode, và đổi tên người dùng nếu bạn đã đổi POSTGRES_USER.

```sh
docker compose exec -T db pg_dump -U nhi -Fc -f /tmp/nhi.backup nhi
docker compose cp db:/tmp/nhi.backup ./private/nhi.backup
```

Phục hồi sẽ **ghi đè** database hiện tại:

```sh
docker compose stop backend worker aws-worker
docker compose cp ./private/nhi.backup db:/tmp/nhi.backup
docker compose exec -T db pg_restore -U nhi -d nhi --clean --if-exists /tmp/nhi.backup
docker compose up -d --wait
```

## Log

- Mọi dịch vụ Python ghi log JSON ra stdout: `docker compose logs -f worker`. Mỗi yêu cầu HTTP có `request_id`, trùng với mã hiện trong thông báo lỗi của dashboard.
- Docker giữ tối đa 5 tệp 10 MB cho mỗi dịch vụ rồi tự xóa tệp cũ.
- Log không chứa token, access key, nội dung sự kiện hay thông điệp lỗi gốc của database. Đổi mức chi tiết bằng `LOG_LEVEL`.
- Sự kiện và cảnh báo trong database chưa có cơ chế tự xóa.

## Xử lý nền

`worker` kiểm tra mỗi 15 giây (`WORKER_INTERVAL_SECONDS`). Nó chỉ chạy phát hiện khi đầu vào thay đổi: log, policy, hồ sơ, baseline, phiên bản quy tắc, hoặc sang ngày UTC mới. Mỗi lần chạy đánh giá lại cả dataset, phù hợp với quy mô lab. Khi lỗi, dataset đó được thử lại sau 1, 2, 4 phút, tối đa một giờ.

## Khi có sự cố

| Hiện tượng | Kiểm tra |
| --- | --- |
| Dashboard báo dịch vụ xử lý nền không phản hồi | `docker compose ps worker`, `docker compose logs --tail 50 worker`, rồi `docker compose restart worker` |
| Trạng thái xử lý là "Có lỗi, đang thử lại" | Log của worker nêu loại lỗi và vị trí mã. Các dataset khác vẫn được xử lý |
| Lần thu thập thất bại | Xem mã lỗi ở Tổng quan, đối chiếu [kết nối AWS](AWS_SETUP.md#5-xử-lý-lỗi) |
| Job có mã `interrupted` | Tiến trình bị dừng giữa chừng. Lần chạy sau tự làm tiếp, không tạo bản trùng |
| Backend không healthy | `docker compose logs migrate backend` |
