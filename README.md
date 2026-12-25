# NHI-threat-detection

**Phát hiện hành vi lạm dụng danh tính phi con người trong môi trường Cloud**

Context-Aware Non-Human Identity Threat Detection in Cloud Environments

Dự án thực tập nghiên cứu cách đối chiếu hoạt động S3 của phiên role EC2 với phạm vi nghiệp vụ đã xác nhận và lịch sử quan sát. Mỗi cảnh báo dự kiến giải thích được dấu hiệu, bằng chứng và phần còn chưa biết.

Sản phẩm thu thập log CloudTrail và cấu hình IAM, EC2, đối chiếu với hồ sơ nghiệp vụ đã duyệt và baseline hành vi, rồi tạo cảnh báo giải thích được trên dashboard. Đây là MVP chạy trên máy cục bộ, có một vai trò quản trị. Phần nào đã kiểm chứng với AWS thật và phần nào chưa được ghi trong [trạng thái dự án](docs/PROJECT_STATE.md).

## Chạy nhanh

Cần Docker có Compose. Demo Mode không cần tài khoản AWS.

1. Tạo tệp cấu hình: `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`).
2. Trong `.env`, đặt `POSTGRES_PASSWORD`, đặt `API_ADMIN_TOKEN` là chuỗi ngẫu nhiên ít nhất 32 ký tự, và chọn `APP_MODE`:
   - `demo`: tự tạo dataset Synthetic để trình diễn.
   - `live`: dùng log của bạn hoặc AWS sandbox.
3. Khởi động toàn bộ sản phẩm:

```sh
docker compose up --build -d --wait
```

Mở <http://127.0.0.1:8088> và đăng nhập bằng `API_ADMIN_TOKEN`. Ở Live Mode, chép tệp CloudTrail vào `private/inbox/<tên-dataset>/`, dịch vụ nền sẽ tự nhập và phân tích.

## Hướng dẫn

| Tài liệu | Dành cho |
| --- | --- |
| [Cài đặt](docs/INSTALLATION.md) | Cài lần đầu, cấu hình, kiểm tra, xử lý lỗi cài đặt |
| [Vận hành](docs/DEPLOYMENT.md) | Các dịch vụ, cập nhật, sao lưu, log, giới hạn triển khai |
| [Sử dụng](docs/USER_GUIDE.md) | Quy trình từ log tới cảnh báo, từng trang dashboard, kịch bản trình diễn |
| [Kết nối AWS](docs/AWS_SETUP.md) | Quyền chỉ đọc, CloudTrail, thu thập theo lịch |
| [Kết quả thực nghiệm](docs/EXPERIMENTAL_RESULTS.md) | So sánh ba phương án trên dữ liệu Synthetic. Xem kèm [giới hạn](docs/KNOWN_LIMITATIONS.md) |
| [Lab thực nghiệm](docs/LAB.md) | Kịch bản kiểm chứng trên sandbox, chi phí, bằng chứng. Chưa chạy |

## Kiểm thử

| Phạm vi | Lệnh |
| --- | --- |
| Backend | `docker compose run --build --rm test` |
| Định dạng mã backend | `docker compose run --build --rm test sh -c "ruff check --no-cache . && ruff format --no-cache --check ."` |
| Giao diện | Trong `frontend/`: `npm ci`, `npm run lint`, `npm test`, `npm run build` |
| Tích hợp toàn hệ thống | `python scripts/integration_test.py`, thêm `--browser` để kiểm tra cả dashboard |
| Bảo mật lúc chạy và độ trễ | `python scripts/system_checks.py` |
| So sánh ba phương án | `docker compose -f compose.yaml -f evaluation/compose.yaml run --build --rm evaluate python run.py --seeds 10` |
| Script lab | `docker compose -f compose.yaml -f lab/compose.yaml run --build --rm lab-test` |

Kiểm thử tích hợp mất khoảng hai đến ba phút, dùng dự án Compose, cổng và volume riêng, không đọc credential AWS.

## Mã nguồn backend

| Đường dẫn trong `backend/` | Nội dung |
| --- | --- |
| `app/core/` | Cấu hình, log JSON, lỗi dùng chung |
| `app/db/` | Kết nối và model dữ liệu |
| `app/schemas.py`, `app/repository.py`, `app/ingestion.py` | Kiểm tra đầu vào, truy cập theo dataset, tiếp nhận sự kiện |
| `app/aws/`, `app/inventory.py` | Truy cập AWS chỉ đọc, thu thập IAM và EC2 |
| `app/cloudtrail/`, `app/normalization.py` | Đọc log, che bí mật, thu thập từ S3, chuẩn hóa |
| `app/analysis/` | Phân tích policy, hồ sơ nghiệp vụ, ngữ cảnh, baseline hành vi, tín hiệu |
| `app/detection/` | Tương quan, phân loại, cảnh báo, sự cố, quy trình xử lý |
| `app/worker.py`, `app/bootstrap.py`, `app/modes.py` | Xử lý nền, khởi tạo database, tách Demo và Live |
| `app/cli.py` | Lệnh thu thập, phân tích và xem kết quả |
| `app/api/` | Health check, API hồ sơ, baseline, tín hiệu và cảnh báo, xác thực, định dạng lỗi, request ID |
| `migrations/`, `tests/` | Migration Alembic, kiểm thử và fixture Synthetic |

Khi đổi model, chạy `alembic revision --autogenerate -m "..."` trong `backend/`, rồi đọc lại migration được sinh. Alembic không tự phát hiện thay đổi của ràng buộc CHECK. Phụ thuộc trực tiếp nằm trong `requirements*.in`, bản khóa kèm hash cho Linux và Python 3.12 nằm trong `requirements*.txt`.

Mã giao diện nằm trong `frontend/src/`: `api.ts` là client duy nhất gọi backend, `pages/` chứa các trang, `charts.tsx` chứa biểu đồ. Kiểm thử trên trình duyệt thật nằm trong `frontend/e2e/`.

## Tài liệu

- Xem [phạm vi và tiêu chí nghiệm thu](docs/PROJECT_SPEC.md), [kiến trúc, schema và API](docs/ARCHITECTURE.md) cùng [mô hình đe dọa](docs/THREAT_MODEL.md).
- Trước khi đóng góp, đọc [AGENTS.md](AGENTS.md), [trạng thái](docs/PROJECT_STATE.md), [lộ trình](docs/ROADMAP.md) và [lịch sử thay đổi](CHANGELOG.md).
- Kiểm thử: [kế hoạch](docs/TEST_PLAN.md), [kết quả phần mềm](docs/TEST_RESULTS.md), [danh mục bằng chứng](docs/EVIDENCE_INDEX.md).
- Khi viết báo cáo, dùng [ghi chú trình bày](docs/REPORT_NOTES.md) và [nguồn tham khảo](docs/REFERENCES.md).

Chỉ dùng sandbox đã được phép. Giữ tệp cấu hình thực, log, bằng chứng và báo cáo gốc ngoài Git.
