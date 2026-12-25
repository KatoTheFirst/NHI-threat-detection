# Kiến trúc dự kiến

Một backend Python chia module, một tiến trình worker theo lô dùng chung mã nghiệp vụ, một API FastAPI và một PostgreSQL. Cách này cho phép kiểm thử từng bước bằng đầu vào cố định và dùng giao dịch cục bộ. React chỉ gọi API. Experimental Lab chạy tách biệt. Phần đã có nằm ở mục [Phase 1](#đã-triển-khai-ở-phase-1), [Phase 2](#đã-triển-khai-ở-phase-2), [Phase 3](#đã-triển-khai-ở-phase-3), [Phase 4](#đã-triển-khai-ở-phase-4), [Phase 5](#đã-triển-khai-ở-phase-5), [Phase 6](#đã-triển-khai-ở-phase-6) và [Phase 7](#đã-triển-khai-ở-phase-7).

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
- **Chưa có.** alert_history.

### Đã triển khai ở Phase 2

Migration 0002 thêm năm bảng: collection_checkpoints, collected_objects, instance_profile_snapshots, workload_snapshots, sts_sessions. Từng trường và API nguồn nằm trong [bảng nguồn dữ liệu](DATA_SOURCES.md).

- **bindings được thay bằng ảnh chụp.** workload_snapshots ghi instance, profile và role thấy được trong mỗi lần thu thập, không suy ra valid_from hay valid_to. Hai lần chụp giống nhau không chứng minh cấu hình không đổi ở giữa. Nhiều workload có thể cùng một role. Khi không xác định được role, role_link ghi lý do.
- **Identity.** IAM và sessionIssuer đều cung cấp ARN cùng unique ID, nên hai nguồn gặp nhau ở cùng một khóa. Thiếu unique ID thì không liên kết. Vì vậy không cần quy tắc gộp như dự kiến ở Phase 1.
- **Phiên STS.** session_ref là SHA-256 của unique ID role, tên phiên, creationDate và access key đã băm. Role chỉ được liên kết khi sessionIssuer không mâu thuẫn với userIdentity.
- **Phiên và instance.** Tên phiên giống instance ID chỉ tạo candidate_instance_id. workload_id chỉ có khi inScopeOf ghi credential được cấp cho instance đó. Điều này cho biết nơi credential được cấp, không cho biết yêu cầu xuất phát từ đâu.
- **Chuẩn hóa tách khỏi tiếp nhận.** Raw event được chuẩn hóa sau, theo normalizer_version. API ngoài bảng ánh xạ có action_status là unsupported. unknown_fields ghi lý do cho trường trống.
- **Checkpoint.** Mỗi tiền tố log có ngày bắt đầu lại. Lần sau lùi thêm hai ngày và bỏ qua tệp đã ghi trong collected_objects. Tệp lỗi tạm thời giữ checkpoint tại ngày đó. Tệp hỏng nội dung bị loại một lần và làm độ phủ thành partial.
- **Sự kiện đến muộn.** details của job ghi out_of_order và earliest_inserted để Phase 4 biết cần đánh giá lại từ mốc nào.
- **Độ phủ.** Thu thập CloudTrail không lỗi vẫn ghi coverage là unknown vì log không cho biết selector có bật đủ hay không.
- **Chỉ đọc.** Mọi client AWS đi qua danh sách thao tác đọc cố định, từ chối root và account khác cấu hình.
- **Bí mật.** Token bị xóa, access key được băm trước khi lưu. IP, ARN, tên phiên và object key vẫn nằm trong payload.

### Đã triển khai ở Phase 3

Quy tắc và giới hạn nằm trong [phân tích quyền và ngữ cảnh](ANALYSIS.md). Migration 0003 mở rộng business_profiles, profile_scopes và detection_signals.

- **Vòng đời hồ sơ.** draft → approved → retired. Mỗi lần sửa bản nháp tăng revision, và lệnh duyệt phải kèm revision đã xem. PostgreSQL chặn hai hồ sơ đã duyệt chồng thời gian. Hồ sơ đã thu hồi vẫn dùng để xét sự kiện trong thời gian nó có hiệu lực.
- **Người duyệt.** Tên lấy từ cấu hình máy chủ, không nhận từ nội dung yêu cầu. Hiện chỉ có một vai trò quản trị dùng token tĩnh.
- **Tín hiệu.** detection_signals chia theo category: configuration cho quyền dư thừa, activity cho thao tác đã ghi nhận, context cho nguồn gốc và độ đầy đủ. Tín hiệu configuration không gắn sự kiện.
- **Đánh giá lại.** Kết quả đổi thì thêm bản ghi có input_revision lớn hơn và giữ bản cũ. Kết quả không đổi thì không ghi. no_match chỉ được ghi khi thay một kết quả cũ.

API thật dưới `/api/v1`, đều cần quyền quản trị:

| Phương thức và đường dẫn | Chức năng |
| --- | --- |
| GET /identities?dataset= | Danh sách identity, phân trang bằng cursor |
| GET /identities/{id}/permissions | Quyền khai báo, theo nghiệp vụ và đã quan sát, trả riêng |
| GET, POST /identities/{id}/profiles | Xem các phiên bản, tạo bản nháp |
| POST /identities/{id}/profiles/suggest | Tạo bản nháp gợi ý |
| POST /profiles/import?dataset= | Nhập YAML hoặc JSON |
| GET, PUT /profiles/{id} | Xem, sửa bản nháp |
| POST /profiles/{id}/approve, /retire | Duyệt, thu hồi |

### Đã triển khai ở Phase 4

Thuật toán nằm trong [baseline hành vi](BEHAVIOR.md). Migration 0004 mở rộng behavioral_profiles và đổi khóa của detection_signals.

- **behavioral_profiles** có segment (workload hoặc unresolved), version, trạng thái duyệt, đặc trưng, tham số, đầu vào học và số sự kiện bị loại. PostgreSQL chặn hai baseline đã duyệt chồng thời gian và chặn hiệu lực nằm trong giai đoạn học.
- **subject_key** xác định đối tượng của tín hiệu: sự kiện, identity, khung giờ hoặc baseline. Khóa này thay hai khóa duy nhất của Phase 3.
- **category behavior** tách tín hiệu lịch sử khỏi tín hiệu nghiệp vụ và cấu hình.
- **Thứ tự phân tích.** Tín hiệu ngữ cảnh chạy trước, tín hiệu hành vi chạy sau. Dựng và duyệt baseline luôn chạy phân tích trước để loại sự kiện đang bị gắn tín hiệu.
- **Truy vấn.** Hồ sơ, policy, role và phiên được nạp theo lô thay vì theo từng sự kiện.

API mới, cần quyền quản trị: GET, POST /identities/{id}/baselines, GET /baselines/{id}, POST /baselines/{id}/approve và /retire.

### Đã triển khai ở Phase 5

Luồng, bảng quyết định và pseudocode nằm trong [Detection Engine](DETECTION.md). Migration 0005 thêm incidents, alert_events, alert_history và mở rộng alerts.

- **alerts** có phân loại, ưu tiên, mức chắc chắn, bằng chứng, giới hạn, khuyến nghị, kết luận khi đóng và revision. group_key duy nhất trong dataset nên chạy lại không tạo bản trùng.
- **incidents** gom các cảnh báo cùng danh tính, cùng phiên, cùng ngày UTC. Mọi giá trị được suy từ các cảnh báo.
- **alert_history** chỉ thêm. Mỗi dòng giữ ảnh chụp trạng thái và bằng chứng tại revision đó.
- **is_current** là false khi dữ liệu mới không còn ủng hộ cảnh báo. Hệ thống không xóa và không tự đóng cảnh báo.

API mới dưới `/api/v1`, đều cần quyền quản trị:

| Phương thức và đường dẫn | Chức năng |
| --- | --- |
| GET /signals?dataset= | Tín hiệu hiện hành, lọc theo loại và danh tính |
| GET /alerts?dataset= | Cảnh báo, lọc theo trạng thái, phân loại, ưu tiên, danh tính, thời gian |
| GET /alerts/{id} | Bằng chứng, tín hiệu, giới hạn, khuyến nghị |
| GET /alerts/{id}/events | Sự kiện gây cảnh báo và sự kiện cùng phiên |
| GET /alerts/{id}/history | Lịch sử bằng chứng và xử lý |
| PATCH /alerts/{id} | Đổi trạng thái, cần revision và lý do |
| GET /incidents?dataset=, GET /incidents/{id} | Sự cố và các cảnh báo thuộc về nó |
| GET /identities/{id} | Danh tính, workload, hồ sơ, baseline, số cảnh báo đang mở |

### Đã triển khai ở Phase 6

- **Triển khai.** nginx phục vụ giao diện và chuyển tiếp `/api/` tới backend, nên trình duyệt chỉ thấy một origin và API không cần CORS. nginx từ chối tên miền lạ và đặt Content-Security-Policy.
- **Phiên đăng nhập.** Trình duyệt đổi API_ADMIN_TOKEN lấy cookie httpOnly, SameSite=Strict, hạn 8 giờ. JavaScript không đọc được cookie và không lưu token. Thao tác ghi bằng cookie cần thêm header X-NHI-Request để chống CSRF. Script vẫn dùng bearer token.
- **Cài đặt.** Bảng system_settings (migration 0006) giữ chế độ thu thập và tham số baseline. Chế độ offline chặn lệnh đọc AWS. Chế độ aws không thể bật thu thập nếu .env chưa bật. Mỗi baseline giữ tham số lúc được dựng.
- **Dữ liệu demo.** Lệnh demo chỉ sinh cấu hình và log Synthetic, không ghi sẵn tín hiệu hay cảnh báo.

API mới dưới `/api/v1`:

| Phương thức và đường dẫn | Chức năng |
| --- | --- |
| POST /auth/login, /auth/logout, GET /auth/session | Phiên của trình duyệt |
| GET /datasets, GET /overview?dataset= | Danh sách dataset, số liệu tổng quan |
| GET /events?dataset=, GET /events/{event_id}?dataset= | Sự kiện, bản ghi CloudTrail đã lưu |
| GET /identities/{id}/policies, /identities/{id}/behavior | Policy đã chụp, hành vi so với baseline |
| GET /collection?dataset= | Các lần thu thập và checkpoint |
| GET, PUT /settings | Cài đặt, thông tin kết nối đã che |

GET /identities có thêm tìm kiếm và bộ lọc, GET /alerts có thêm order=priority.

### Đã triển khai ở Phase 7

```mermaid
flowchart LR
  F[Tệp trong inbox] --> W[worker]
  A[AWS sandbox] -->|chỉ đọc| C[aws-worker]
  C --> DB[(PostgreSQL của chế độ)]
  W <--> DB
  B[backend] <--> DB
  D[Dashboard] <--> N[nginx] <--> B
```

- **Hai chế độ, hai database.** APP_MODE chọn database: POSTGRES_DB cho live, thêm hậu tố `_demo` cho demo. Database ghi nhớ chế độ của mình (system_settings.app_mode). Tạo dataset sai loại hoặc mở database sai chế độ đều bị từ chối.
- **bootstrap** chạy một lần mỗi khi khởi động: tạo database, migration, gán chế độ, nạp dữ liệu demo nếu cần. Các dịch vụ khác chờ bước này xong.
- **worker** nhập tệp trong inbox và chạy Detection Engine. detection_runs lưu fingerprint của mọi đầu vào (số sự kiện, policy, hồ sơ, baseline, phiên bản quy tắc, ngày UTC). Fingerprint không đổi thì không chạy lại.
- **aws-worker** chỉ thu thập, không phân tích. Tách riêng để credential không có mặt ở nơi xử lý nội dung log.
- **Độ bền.** Mỗi vai trò worker chỉ có một tiến trình hoạt động nhờ advisory lock. Lỗi của một dataset không chặn dataset khác. Mất database thì chờ và thử lại. Job bị ngắt giữa chừng được đóng với mã interrupted.
- **Health check.** Worker ghi nhịp vào worker_status. Docker và dashboard cùng đọc nhịp này, quá 10 phút là không phản hồi.
- **Provenance.** Từ cảnh báo truy được tín hiệu, sự kiện chuẩn hóa kèm phiên bản, bản ghi gốc kèm SHA-256 và vị trí trong tệp, rồi tới lần thu thập.

Migration 0007 thêm detection_runs, worker_status và system_settings.app_mode. Không dùng message queue: một PostgreSQL và vòng lặp định kỳ đủ cho quy mô MVP.

## Hợp đồng HTTP dự kiến

Tiền tố `/api/v1`, JSON, thời gian ISO 8601 UTC. Mọi truy vấn bị giới hạn theo dataset được cấp phép. Danh sách nhận cursor và limit (mặc định 25, tối đa 100), trả `{items, next_cursor}`. Các tên trong ngoặc nhọn mô tả trường, chưa phải phản hồi thật. API thật nằm ở các mục Phase 3, 4 và 5, có thể khác bảng này.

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
