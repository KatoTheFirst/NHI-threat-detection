# Hướng dẫn cài đặt

## Yêu cầu

| Thành phần | Ghi chú |
| --- | --- |
| Docker Desktop hoặc Docker Engine có Compose | Đã kiểm tra với Docker 29.9.2, Compose 5.6.1 trên Windows 11 |
| Git | Để lấy mã nguồn |
| Khoảng 3 GB đĩa trống | Cho image và database |
| AWS account sandbox | Chỉ cần cho AWS Live Mode đọc trực tiếp từ AWS |

Python và Node.js chỉ cần khi chạy kiểm thử giao diện hoặc kiểm thử tích hợp.

## Các bước

1. Lấy mã nguồn:

   ```sh
   git clone https://github.com/KatoTheFirst/NHI-threat-detection
   cd NHI-threat-detection
   ```

2. Tạo `.env` từ mẫu: `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`). Git bỏ qua tệp này.
3. Đặt ba giá trị trong `.env`:

   | Biến | Giá trị |
   | --- | --- |
   | POSTGRES_PASSWORD | Mật khẩu database cục bộ mới. Nếu có ký tự `$`, đặt cả giá trị trong nháy đơn |
   | API_ADMIN_TOKEN | Chuỗi ngẫu nhiên ít nhất 32 ký tự, dùng để đăng nhập dashboard |
   | APP_MODE | `demo` để xem thử với dữ liệu Synthetic, `live` để dùng log của bạn |

   Tạo chuỗi ngẫu nhiên trong PowerShell: `[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')`. Trên Linux hoặc macOS: `openssl rand -hex 32`.

4. Khởi động: `docker compose up --build -d --wait`. Lần đầu mất vài phút để tải image.
5. Kiểm tra:

   ```sh
   docker compose ps
   docker compose run --rm collector check-config
   curl http://127.0.0.1:8088/api/v1/health/ready
   ```

   Trong PowerShell dùng `curl.exe`. Kết quả mong đợi: `db`, `backend`, `worker`, `frontend` ở trạng thái healthy, `check-config` in `ok`, và API trả `"status":"ok"`. `migrate` ở trạng thái exited (0) là đúng.

6. Mở <http://127.0.0.1:8088> và làm theo [hướng dẫn sử dụng](USER_GUIDE.md).

## Lỗi thường gặp

| Hiện tượng | Cách xử lý |
| --- | --- |
| `Set POSTGRES_PASSWORD in .env` | Chưa tạo `.env` hoặc chưa đặt mật khẩu |
| `Invalid or missing configuration: ...` | Sửa các biến được nêu tên. Xem `docker compose logs migrate` |
| `port is already allocated` | Đổi `POSTGRES_PORT`, `BACKEND_PORT` hoặc `FRONTEND_PORT` |
| `additional privileges requested` trên Windows | Terminal đang ở đường dẫn có ổ đĩa viết thường (`d:\...`). Chuyển sang `D:\...` rồi chạy lại |
| `migrate` lỗi sau khi đổi POSTGRES_PASSWORD | Volume cũ giữ mật khẩu cũ. Đặt lại mật khẩu cũ, hoặc đổi trong PostgreSQL |
| `This database belongs to ... mode` | POSTGRES_DB đang trỏ tới database của chế độ khác. Dùng lại tên mặc định |
| `This database already holds datasets that do not belong to live mode` | Database có dataset Synthetic tạo trước Phase 7. Đặt POSTGRES_DB thành tên mới cho Live Mode, dữ liệu cũ vẫn còn |

## Gỡ cài đặt

`docker compose down` dừng và giữ dữ liệu. `docker compose down -v` **xóa vĩnh viễn** database của cả hai chế độ.
