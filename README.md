# NHI-threat-detection

**Phát hiện hành vi lạm dụng danh tính phi con người trong môi trường Cloud**

Context-Aware Non-Human Identity Threat Detection in Cloud Environments

Dự án thực tập nghiên cứu cách đối chiếu hoạt động S3 của phiên role EC2 với phạm vi nghiệp vụ đã xác nhận và lịch sử quan sát. Mỗi cảnh báo dự kiến giải thích được dấu hiệu, bằng chứng và phần còn chưa biết.

**Phase 1** có nền tảng backend: FastAPI, PostgreSQL, schema, migration, tiếp nhận sự kiện có chống trùng và health check. Chưa có thu thập AWS, thuật toán phát hiện, xác thực hay giao diện.

## Chạy cục bộ

Cần Docker có Compose. Không cần tài khoản AWS.

1. Tạo tệp cấu hình: `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`).
2. Mở `.env`, đặt `POSTGRES_PASSWORD` là một mật khẩu cục bộ mới. Nếu mật khẩu có ký tự `$`, đặt cả giá trị trong nháy đơn.
3. Khởi động database, chạy migration rồi mở API:

```sh
docker compose up --build -d --wait backend
curl http://127.0.0.1:8000/api/v1/health/ready
```

Trong PowerShell, dùng `curl.exe`. Khi sẵn sàng, API trả `{"status":"ok","database":"ok","schema_revision":"0001"}`. `/api/v1/health/live` chỉ cho biết tiến trình còn chạy. Tài liệu API ở <http://127.0.0.1:8000/docs>.

| Việc cần làm | Lệnh |
| --- | --- |
| Chạy kiểm thử | `docker compose run --build --rm test` |
| Kiểm tra định dạng mã | `docker compose run --build --rm test sh -c "ruff check --no-cache . && ruff format --no-cache --check ."` |
| Xem log JSON | `docker compose logs -f backend` |
| Dừng, giữ dữ liệu | `docker compose down` |
| Dừng và **xóa toàn bộ dữ liệu cục bộ** | `docker compose down -v` |

Kiểm thử tạo database tạm `nhi_test_*` rồi tự xóa, không đụng dữ liệu phát triển. Nếu cổng 5432 hoặc 8000 đã bị chiếm, đổi `POSTGRES_PORT` hoặc `BACKEND_PORT` trong `.env`. Đổi `POSTGRES_PASSWORD` sau lần chạy đầu không đổi mật khẩu của volume đã có.

Trên Windows, nếu build dừng ở `additional privileges requested`, terminal đang ở đường dẫn có ký tự ổ đĩa viết thường (`d:\...`). Chuyển lại bằng chữ hoa, ví dụ `cd D:\...`, rồi chạy lại.

## Mã nguồn backend

| Đường dẫn trong `backend/` | Nội dung |
| --- | --- |
| `app/core/` | Cấu hình, log JSON, lỗi dùng chung |
| `app/db/` | Kết nối và model dữ liệu |
| `app/schemas.py`, `app/repository.py`, `app/ingestion.py` | Kiểm tra đầu vào, truy cập theo dataset, tiếp nhận sự kiện |
| `app/api/` | Health check, định dạng lỗi, request ID |
| `migrations/`, `tests/` | Migration Alembic, kiểm thử và fixture Synthetic |

Khi đổi model, chạy `alembic revision --autogenerate -m "..."` trong `backend/`, rồi đọc lại migration được sinh. Alembic không tự phát hiện thay đổi của ràng buộc CHECK. Phụ thuộc trực tiếp nằm trong `requirements*.in`, bản khóa kèm hash cho Linux và Python 3.12 nằm trong `requirements*.txt`.

## Tài liệu

- Xem [phạm vi và tiêu chí nghiệm thu](docs/PROJECT_SPEC.md), [kiến trúc, schema và API](docs/ARCHITECTURE.md) cùng [mô hình đe dọa](docs/THREAT_MODEL.md).
- Trước khi đóng góp, đọc [AGENTS.md](AGENTS.md), [trạng thái](docs/PROJECT_STATE.md), [lộ trình](docs/ROADMAP.md) và [lịch sử thay đổi](CHANGELOG.md).
- Khi viết báo cáo, dùng [ghi chú trình bày](docs/REPORT_NOTES.md) và [nguồn tham khảo](docs/REFERENCES.md).

Chỉ dùng sandbox đã được phép. Giữ tệp cấu hình thực, log, bằng chứng và báo cáo gốc ngoài Git.
