# Kiến trúc dự kiến

Một backend Python chia module, một tiến trình worker theo lô dùng chung mã nghiệp vụ, một API FastAPI và một PostgreSQL. Cách này cho phép kiểm thử từng bước bằng đầu vào cố định và dùng giao dịch cục bộ. React chỉ gọi API. Experimental Lab chạy tách biệt. Đến Phase 1 mới có nền backend và schema, xem [phần đã triển khai](#đã-triển-khai-ở-phase-1).

## Luồng dữ liệu và trách nhiệm

```mermaid
flowchart LR
  L[Experimental Lab] -.-> A[AWS sandbox]
  A --> C[AWS Collector]
  C -->|snapshot| I[Identity Inventory]
  C -->|CloudTrail| N[Event Normalizer]
  I --> P[Permission Analyzer]
  N --> B[Behavioral Analyzer]
  N --> X[Context Analyzer]
  I --> X
  P --> X
  B --> X
  M[Business Profile Manager] --> X
  X --> D[Detection Engine]
  D --> H[Alert Manager]
  H --> Q[Backend API]
  I --> Q
  Q --> M
  F[Frontend Dashboard] <--> Q
```

Mũi tên chỉ hướng truyền dữ liệu hoặc yêu cầu. PostgreSQL lưu trạng thái giữa các bước theo schema bên dưới.

1. **Experimental Lab** ghi kỳ vọng và mốc UTC cho ca được phép, giữ bằng chứng riêng. **AWS Collector** đọc snapshot IAM/EC2 và tệp trail từ vùng lưu trữ được cấp quyền. Theo dõi từng nguồn, phạm vi selector và checkpoint. Event history chỉ hỗ trợ đối chiếu management events, không thay thế S3 Data Events [1–2, 7].
2. **Identity Inventory** lập lịch sử instance → profile → role [5]. **Event Normalizer** ánh xạ eventID, eventTime, eventSource, eventName, userIdentity, requestParameters, resources và errorCode nếu có [3–4]. Tách bucket và key trước khi che dữ liệu. Không ghi token hoặc khóa vào log. Cô lập bản ghi lỗi, báo số lượng và nguyên nhân.
3. **Permission Analyzer** trích Allow, Deny, Action, Resource, Condition từ policy gắn role. Tách trust policy khỏi quyền S3. Điều kiện chưa hỗ trợ hoặc thiếu lớp chính sách cho kết quả quyền hiệu lực Unknown [6]. **Business Profile Manager** lưu bản nháp và phiên bản được quản trị viên duyệt, kiểm tra khoảng hiệu lực không chồng nhau.
4. **Behavioral Analyzer** đếm theo role, hành động, phạm vi và giờ UTC trong cửa sổ trước sự kiện, loại chính sự kiện đang xét. Tách nguồn và loại cửa sổ mất độ phủ. Ngưỡng mẫu và độ dài cửa sổ là tham số có phiên bản, cần hiệu chỉnh bằng kiểm thử.
5. **Context Analyzer** dùng sessionIssuer và định danh phiên đã giả danh hóa để tìm role và ứng viên EC2 tại eventTime. Không dùng riêng tên phiên hoặc IP để khẳng định nguồn. Nhiều ứng viên hoặc khoảng lịch sử trống dẫn tới Unknown. Chọn hồ sơ đã duyệt có hiệu lực tại thời điểm đó.
6. **Detection Engine** đánh giá từng quy tắc trong [mô hình đe dọa](THREAT_MODEL.md). **Alert Manager** nhóm theo role, phiên, quy tắc và cửa sổ UTC cố định, giữ từng bằng chứng. Nếu phiên chưa rõ, dùng khóa riêng từng sự kiện. Không tự đóng khi dữ liệu đến muộn.
7. **Backend API** kiểm soát quyền đọc và ghi, chỉ xuất định danh nội bộ và bằng chứng đã che. **Frontend Dashboard** hiển thị tình trạng nguồn, danh tính, hồ sơ, cảnh báo và dòng thời gian.

## Schema logic PostgreSQL

Mỗi bảng có id nội bộ. Các khóa kết thúc bằng _id tham chiếu thực thể tương ứng. Dùng timestamptz, khoảng nửa mở [từ, đến), tách dataset theo sandbox và nguồn kiểm chứng. Không join chéo dataset.

| Bảng | Thuộc tính và ràng buộc chính |
| --- | --- |
| datasets, collection_runs | provenance, verification_ref, dataset_id, source, coverage, checkpoint, status, rejected_count |
| roles, instances, bindings | Khóa AWS nội bộ duy nhất trong dataset. bindings(role_id, instance_id, profile_ref, observed_at, valid_from, valid_to, evidence_ref), cho phép mốc chưa rõ |
| policy_snapshots | role_id, loại, version, observed_at, tài liệu hạn chế truy cập, digest |
| sessions, events | sessions(role_id, session_ref, first_seen, last_seen). events(dataset_id, event_uid, session_id nullable, occurred_at, received_at, action, resource_ref, outcome, evidence_ref). UNIQUE(dataset_id, event_uid) |
| business_profiles, profile_scopes | role_id, version, status, approver_ref, valid_from, valid_to. Mỗi scope thuộc một phiên bản, giữ nguyên tổ hợp workload, action, bucket, prefix, giờ |
| baselines | role_id, window_start, window_end, model_version, counts, coverage |
| evaluations | event_id, rule_version, profile_id, baseline_id, binding_id, result, reasons, input_revision. Cho phép thiếu khóa ngữ cảnh, lưu lý do |
| alerts, alert_evidence, alert_history | group_key duy nhất trong dataset, status, revision. Liên kết nhiều–nhiều với evaluations, lịch sử actor_ref, thời điểm và lý do |

Index theo phiên và thời gian sự kiện, trạng thái và thời gian cảnh báo. Chốt checkpoint sau khi ghi lô thành công. Replay cùng đầu vào không phát sinh đánh giá trùng. Khi có bằng chứng mới, tăng input_revision và đánh giá lại cửa sổ bị ảnh hưởng, giữ kết quả cũ để kiểm toán.

### Đã triển khai ở Phase 1

Bảng trên là thiết kế đích. Migration 0001 tạo 13 bảng, tên gọi trong mã như sau.

| Bảng thật | Tương ứng và khác biệt |
| --- | --- |
| datasets | data_status gồm verified (AWS-Verified), synthetic, simulated, unknown. Mặc định unknown. verified bắt buộc có verification_ref |
| collection_jobs | collection_runs. Đếm received, inserted, duplicate, conflict, rejected |
| identities, workloads | roles, instances. Khóa gồm dataset, account và ARN. identities thêm unique ID của IAM vì role tạo lại cùng tên dùng lại ARN [9] |
| iam_policy_snapshots | policy_snapshots |
| raw_events, normalized_events | events được tách đôi để giữ bản đã nhận và cho phép chuẩn hóa lại theo normalizer_version |
| business_profiles, profile_scopes | Giữ nguyên |
| behavioral_profiles | baselines |
| detection_signals | evaluations |
| alerts, alert_signals | alerts, alert_evidence |

- **Dataset.** Bản ghi thừa hưởng data_status từ dataset. Khóa ngoại ghép (dataset_id, id) khiến PostgreSQL từ chối liên kết chéo dataset. Ngoại lệ là profile_scopes, chỉ thuộc dataset qua hồ sơ cha.
- **Chống trùng.** UNIQUE(dataset_id, account_id, event_id) với INSERT ... ON CONFLICT DO NOTHING. account_id là recipientAccountId, có thể khác account gọi [4]. Có dataset_id trong khóa để fixture không chặn sự kiện thật trùng ID. Cùng khóa mà khác nội dung được đếm là conflict và giữ bản đầu tiên.
- **Provenance.** Mỗi raw event giữ occurred_at, received_at, source, source_ref, collection_job_id và SHA-256 của payload.
- **Chưa có.** bindings (role–instance theo thời gian), sessions, alert_history và ràng buộc hồ sơ đã duyệt không chồng thời gian. Workload vì vậy chưa liên kết với role. API mới có /health/live và /health/ready.
- **Giới hạn.** payload lưu nguyên bản, chưa che dữ liệu. Phải loại token và khóa truy cập trước khi nhận log thật.

## Hợp đồng HTTP dự kiến

Tiền tố `/api/v1`, JSON, thời gian ISO 8601 UTC. Mọi truy vấn bị giới hạn theo dataset được cấp phép. Danh sách nhận cursor và limit (mặc định 25, tối đa 100), trả `{items, next_cursor}`. Các tên trong ngoặc nhọn mô tả trường, chưa phải phản hồi thật.

| Phương thức và đường dẫn | Đầu vào → đầu ra |
| --- | --- |
| GET /coverage | from, to → source, interval, gaps, verification |
| GET /identities | cursor, limit → danh sách role, trạng thái liên kết và hồ sơ |
| GET /identities/{id} | at → role, bindings, policy_summary, profile, baseline, unknown_reasons |
| GET /events | role_id, session_id, from, to → danh sách sự kiện đã che và outcome |
| POST /identities/{id}/profiles | purpose, scopes, valid_from, valid_to → 201 với id, version, draft |
| POST /profiles/{id}/approve | version → 200 với phiên bản đã duyệt và thời điểm xác nhận |
| GET /alerts | status, role_id, from, to → danh sách cảnh báo và provenance |
| GET /alerts/{id} | → reasons, rule_version, evidence, context, gaps, history, revision |
| PATCH /alerts/{id} | status, reason, revision → 200 với trạng thái và revision mới |

Đọc thành công trả 200. Chỉ quản trị viên ghi hồ sơ, chỉ người phân tích cập nhật cảnh báo (open → reviewing → closed, cho mở lại kèm lý do). Danh tính người ghi lấy từ phiên xác thực. Lỗi `{code, message, request_id}` dùng 401 khi chưa xác thực, 403 khi thiếu quyền, 404 khi không tìm thấy, 409 khi xung đột phiên bản, 422 khi sai dữ liệu. Thiếu bằng chứng là kết quả nghiệp vụ. Xem [nguồn AWS](REFERENCES.md).
