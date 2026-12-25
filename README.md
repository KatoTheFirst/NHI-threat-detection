# NHI-threat-detection

**Phát hiện hành vi lạm dụng danh tính phi con người trong môi trường Cloud**

Context-Aware Non-Human Identity Threat Detection in Cloud Environments

Dự án thực tập nghiên cứu cách đối chiếu hoạt động S3 của phiên role EC2 với phạm vi nghiệp vụ đã xác nhận và lịch sử quan sát. Mỗi cảnh báo dự kiến giải thích được dấu hiệu, bằng chứng và phần còn chưa biết.

**Phase 6** có dashboard React, backend FastAPI và PostgreSQL, bộ thu thập IAM, EC2, CloudTrail chỉ đọc, bộ chuẩn hóa sự kiện, phân tích quyền khai báo, hồ sơ nghiệp vụ, baseline hành vi và Detection Engine tạo cảnh báo giải thích được. Phần đọc IAM và EC2 đã chạy được trên sandbox nhưng sandbox chưa có role EC2. Phần đọc CloudTrail từ S3 **chưa kiểm chứng trên account thật**. Chưa có phân quyền nhiều vai trò.

## Chạy cục bộ

Cần Docker có Compose. Không cần tài khoản AWS.

1. Tạo tệp cấu hình: `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`).
2. Mở `.env`, đặt `POSTGRES_PASSWORD` là một mật khẩu cục bộ mới và `API_ADMIN_TOKEN` là chuỗi ngẫu nhiên ít nhất 32 ký tự. Nếu mật khẩu có ký tự `$`, đặt cả giá trị trong nháy đơn.
3. Khởi động database, chạy migration rồi mở API:

```sh
docker compose up --build -d --wait frontend
curl http://127.0.0.1:8000/api/v1/health/ready
```

Trong PowerShell, dùng `curl.exe`. Khi sẵn sàng, API trả `{"status":"ok","database":"ok","schema_revision":"0006"}`. `/api/v1/health/live` chỉ cho biết tiến trình còn chạy. Tài liệu API ở <http://127.0.0.1:8000/docs>.

Sau khi cập nhật mã nguồn, luôn chạy lại `docker compose up --build -d --wait frontend` trước các lệnh khác. Lệnh này build cả image `migrate` để nâng cấp schema. Nếu `/health/ready` báo sai phiên bản schema, đó là dấu hiệu bước này bị bỏ qua.

| Việc cần làm | Lệnh |
| --- | --- |
| Chạy kiểm thử | `docker compose run --build --rm test` |
| Kiểm thử giao diện | Trong `frontend/`: `npm ci`, `npm run lint`, `npm test`, `npm run build` |
| Kiểm tra định dạng mã | `docker compose run --build --rm test sh -c "ruff check --no-cache . && ruff format --no-cache --check ."` |
| Xem log JSON | `docker compose logs -f backend` |
| Dừng, giữ dữ liệu | `docker compose down` |
| Dừng và **xóa toàn bộ dữ liệu cục bộ** | `docker compose down -v` |

Kiểm thử tạo database tạm `nhi_test_*` rồi tự xóa, không đụng dữ liệu phát triển. Nếu cổng 5432 hoặc 8000 đã bị chiếm, đổi `POSTGRES_PORT` hoặc `BACKEND_PORT` trong `.env`. Đổi `POSTGRES_PASSWORD` sau lần chạy đầu không đổi mật khẩu của volume đã có.

Trên Windows, nếu build dừng ở `additional privileges requested`, terminal đang ở đường dẫn có ký tự ổ đĩa viết thường (`d:\...`). Chuyển lại bằng chữ hoa, ví dụ `cd D:\...`, rồi chạy lại.

## Dashboard

Mở <http://127.0.0.1:8088> và đăng nhập bằng `API_ADMIN_TOKEN`. Khi chưa có dữ liệu, tạo dataset trình diễn:

```sh
docker compose run --build --rm collector demo --dataset demo-synthetic
```

Lệnh này sinh cấu hình và log **Synthetic** cho ba role, rồi để đúng pipeline của sản phẩm tạo ra tín hiệu và cảnh báo. Dataset luôn mang nhãn Synthetic, dashboard hiện dải sọc cảnh báo để không nhầm với dữ liệu AWS.

Hướng dẫn từng trang và kịch bản trình diễn nằm trong [hướng dẫn dashboard](docs/DASHBOARD.md).

**Phạm vi:** dashboard và API chỉ nghe trên `127.0.0.1`. Không mở ra mạng ngoài khi chưa có HTTPS và phân quyền nhiều người dùng.

## Thu thập dữ liệu

Import tệp CloudTrail không cần AWS. Đặt tệp `.json` hoặc `.json.gz` vào `private/cloudtrail/` (Git bỏ qua thư mục này):

```sh
docker compose run --build --rm collector cloudtrail-file /import/ten-tep.json.gz --dataset import-1
docker compose run --rm collector status --dataset import-1
```

Mỗi dataset chỉ chứa một loại dữ liệu. Mặc định là `unknown`. Với dữ liệu tự tạo, thêm `--data-status synthetic` hoặc `simulated`. Báo cáo in ra gồm số sự kiện mới, trùng, xung đột, bị loại, đến muộn và độ phủ. Mã thoát 0 là đạt, 1 là có phần lỗi, 2 là không chạy được.

Để đọc trực tiếp từ AWS, làm theo [hướng dẫn kết nối](docs/AWS_SETUP.md). Ý nghĩa và nguồn của từng trường nằm trong [bảng nguồn dữ liệu](docs/DATA_SOURCES.md).

## Hồ sơ nghiệp vụ và tín hiệu

1. Đặt `API_ADMIN_TOKEN` trong `.env` (ít nhất 32 ký tự ngẫu nhiên) rồi khởi động lại backend. API này tắt khi token trống.
2. Viết hồ sơ theo [tệp mẫu](backend/tests/fixtures/synthetic_profile.yaml), đặt vào `private/profiles/` và nhập vào dataset đã có identity. Lệnh trả về `profile_id` của bản nháp:

   ```sh
   docker compose run --rm collector profile-import /profiles/ho-so.yaml --dataset import-1
   ```

3. Xem lại và duyệt bản nháp tại <http://127.0.0.1:8000/docs>: bấm Authorize, gọi `GET /profiles/{id}`, rồi `POST /profiles/{id}/approve` với đúng `revision` vừa xem. Hồ sơ chưa duyệt không được dùng để đối chiếu.
4. Phân tích và xem kết quả:

   ```sh
   docker compose run --rm collector analyze --dataset import-1
   docker compose run --rm collector signals --dataset import-1
   ```

Đặt `valid_from` nếu cần xét các sự kiện cũ. Nếu để trống, hồ sơ có hiệu lực từ lúc duyệt. Tín hiệu là căn cứ để xem xét, không phải kết luận tấn công. Cách tính và giới hạn nằm trong [phân tích quyền và ngữ cảnh](docs/ANALYSIS.md).

## Baseline hành vi

Baseline được dựng và duyệt qua API, tại <http://127.0.0.1:8000/docs>:

1. `POST /identities/{id}/baselines` với `window_start`, `window_end` của một giai đoạn hoạt động bình thường. Chỉ đặt `coverage_confirmed: true` khi có căn cứ rằng log của giai đoạn đó đầy đủ. Lệnh trả về một bản nháp cho mỗi workload.
2. Xem `features`, `excluded` rồi gọi `POST /baselines/{id}/approve`.
3. Chạy lại `analyze` và `signals` như trên.

Cần ít nhất 5 ngày hoạt động để so tính mới và khoảng ba tuần để so tần suất riêng cho ngày thường và cuối tuần. Công thức, pseudocode và giới hạn nằm trong [baseline hành vi](docs/BEHAVIOR.md).

## Phát hiện và cảnh báo

```sh
docker compose run --rm collector detect --dataset import-1
docker compose run --rm collector alerts --dataset import-1
```

`detect` chạy toàn bộ luồng: chuẩn hóa, sinh tín hiệu, tương quan, phân loại và cập nhật cảnh báo. Chạy lại với cùng dữ liệu không tạo cảnh báo mới. Xem chi tiết và xử lý cảnh báo qua API tại <http://127.0.0.1:8000/docs>: `GET /alerts`, `GET /alerts/{id}`, `GET /alerts/{id}/events`, `PATCH /alerts/{id}`.

Mức ưu tiên là thứ tự nên xem xét, không phải xác suất bị tấn công. Bảng phân loại, sơ đồ và pseudocode nằm trong [Detection Engine](docs/DETECTION.md).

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
| `app/cli.py` | Lệnh thu thập, phân tích và xem kết quả |
| `app/api/` | Health check, API hồ sơ, baseline, tín hiệu và cảnh báo, xác thực, định dạng lỗi, request ID |
| `migrations/`, `tests/` | Migration Alembic, kiểm thử và fixture Synthetic |

Khi đổi model, chạy `alembic revision --autogenerate -m "..."` trong `backend/`, rồi đọc lại migration được sinh. Alembic không tự phát hiện thay đổi của ràng buộc CHECK. Phụ thuộc trực tiếp nằm trong `requirements*.in`, bản khóa kèm hash cho Linux và Python 3.12 nằm trong `requirements*.txt`.

Mã giao diện nằm trong `frontend/src/`: `api.ts` là client duy nhất gọi backend, `pages/` chứa các trang, `charts.tsx` chứa biểu đồ. Kiểm thử trên trình duyệt thật nằm trong `frontend/e2e/`.

## Tài liệu

- Xem [phạm vi và tiêu chí nghiệm thu](docs/PROJECT_SPEC.md), [kiến trúc, schema và API](docs/ARCHITECTURE.md) cùng [mô hình đe dọa](docs/THREAT_MODEL.md).
- Trước khi đóng góp, đọc [AGENTS.md](AGENTS.md), [trạng thái](docs/PROJECT_STATE.md), [lộ trình](docs/ROADMAP.md) và [lịch sử thay đổi](CHANGELOG.md).
- Khi viết báo cáo, dùng [ghi chú trình bày](docs/REPORT_NOTES.md) và [nguồn tham khảo](docs/REFERENCES.md).

Chỉ dùng sandbox đã được phép. Giữ tệp cấu hình thực, log, bằng chứng và báo cáo gốc ngoài Git.
