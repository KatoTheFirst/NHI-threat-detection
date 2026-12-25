# Detection Engine

Engine gọi các module đã có, gom tín hiệu thành cảnh báo và giữ bằng chứng. Mã nằm trong [classify.py](../backend/app/detection/classify.py), [correlate.py](../backend/app/detection/correlate.py), [engine.py](../backend/app/detection/engine.py) và [workflow.py](../backend/app/detection/workflow.py).

Cảnh báo giúp con người quyết định nên xem gì trước. Nó không kết luận có tấn công, và hệ thống không tự thay đổi IAM.

## Luồng xử lý

```mermaid
flowchart TD
  E[Sự kiện CloudTrail thô] --> N[Chuẩn hóa và xác định NHI]
  N --> S[Sinh tín hiệu cho từng sự kiện]
  P[Policy đã chụp] --> S
  B[Hồ sơ nghiệp vụ đã duyệt] --> S
  H[Baseline đã duyệt] --> S
  S --> F{Facet của sự kiện}
  F -->|Ngoài phạm vi, thành công| F1[scope]
  F -->|Ngoài phạm vi, bị từ chối hoặc lỗi| F2[attempt]
  F -->|Mạng hoặc workload không khớp hồ sơ| F3[context]
  F -->|Chỉ khác baseline| F4[behavior]
  F -->|Thiếu dữ liệu| F5[insufficient]
  F1 & F2 & F3 & F4 --> G[Gom theo phiên và ngày UTC]
  C[Thay đổi quyền trong 24 giờ trước] --> G
  G --> K[Phân loại và xếp ưu tiên]
  F5 --> K
  S -->|Quyền khai báo dư thừa| K
  K --> A[Cảnh báo, sự cố, lịch sử]
```

| Bước yêu cầu | Nơi thực hiện |
| --- | --- |
| 1–2. Tiếp nhận sự kiện, xác định NHI | normalize_pending |
| 3–7. Policy, hồ sơ, baseline, phân tích, tín hiệu | analyze_dataset. Mỗi dữ liệu được chọn theo thời điểm sự kiện |
| 8–9. Tương quan, phân loại | correlate, classify, prioritize |
| 10. Lưu bằng chứng | DetectionEngine._save |

## Phân loại

Không có điểm số hay trọng số. Mỗi sự kiện có đúng một facet, chọn theo thứ tự từ trên xuống, nên một sự kiện không tạo nhiều cảnh báo giống nhau.

| Facet | Điều kiện trên chính sự kiện | Phân loại gốc |
| --- | --- | --- |
| scope | ActionOutside hoặc ResourceOutside, yêu cầu thành công | business_scope_violation |
| attempt | Như trên, yêu cầu bị từ chối hoặc trả lỗi | attempted_scope_violation |
| insufficient | Như trên, không rõ kết quả | insufficient_evidence |
| context | Mạng ngoài hồ sơ, hoặc credential cấp cho workload ngoài hồ sơ | context_mismatch |
| behavior | Chỉ có tín hiệu khác baseline | behavioral_anomaly |

Ngoài sự kiện, quyền khai báo dư thừa tạo configuration_exposure, và phần thiếu dữ liệu được gộp thành một insufficient_evidence cho mỗi danh tính. attempted_scope_violation là loại được thêm vào sáu loại ban đầu, để yêu cầu bị từ chối không bị lẫn với vi phạm đã xảy ra.

### Khi nào nâng lên suspected_nhi_abuse

Tín hiệu được xếp vào khía cạnh. Nhiều tín hiệu cùng khía cạnh thường có chung nguyên nhân, nên chỉ tính một lần. Ví dụ, một lệnh xóa lạ sinh cả ActionOutsideBusinessScope lẫn NewAPI, nhưng đó vẫn là một dấu hiệu.

| Khía cạnh | Tín hiệu |
| --- | --- |
| operation | ActionOutside, ResourceOutside, NewAPI, NewResource |
| origin | UnexpectedNetworkContext, UnmappedWorkload (match), NewSource |
| client | NewClient |
| volume | UnusualRequestFrequency |
| permission_change | Policy hoặc boundary của role bị đổi thành công trong 24 giờ trước đó |

Trong cùng một phiên và cùng ngày UTC:

1. **Vi phạm có dấu hiệu độc lập.** Facet scope, cộng ít nhất một trong origin, volume, permission_change. client không đủ, vì user agent do phía gọi tự khai.
2. **Ngữ cảnh sai kèm hành vi đổi.** Facet context có yêu cầu thành công, cộng ít nhất hai khía cạnh khác ngoài origin. Điều kiện này xét trường hợp credential bị dùng ở nơi khác nhưng vẫn làm việc trong phạm vi được duyệt.

Yêu cầu bị từ chối không bao giờ tự thành nghi ngờ lạm dụng. Phân loại này có mức chắc chắn cao nhất là medium và lấy theo phần bằng chứng yếu hơn.

### Mức ưu tiên

| Phân loại | Ưu tiên |
| --- | --- |
| suspected_nhi_abuse | critical nếu có ghi hoặc xóa, còn lại high |
| business_scope_violation | high nếu có ghi hoặc xóa, còn lại medium |
| context_mismatch | medium nếu sai workload, low nếu chỉ sai mạng |
| behavioral_anomaly | medium nếu từ hai khía cạnh trong phiên, còn lại low |
| configuration_exposure | medium nếu danh tính đã có thao tác thành công ngoài phạm vi, còn lại low |
| attempted_scope_violation | low |
| insufficient_evidence | info |

Ưu tiên là thứ tự nên xem xét, không phải xác suất. Các điều kiện và ngưỡng 24 giờ là lựa chọn thiết kế, chưa được đánh giá trên dữ liệu thật.

## Tương quan và chống trùng

- **Cảnh báo** gom các sự kiện cùng danh tính, phiên, ngày UTC, facet, API và nhóm tài nguyên. Khóa không chứa phân loại, nên khi được nâng mức, cảnh báo vẫn giữ ID và lịch sử.
- **Sự cố** gom các cảnh báo cùng danh tính, phiên và ngày UTC.
- **Tần suất** nói về một khung giờ, nên là cảnh báo riêng, đặt trong sự cố của phiên nếu cả khung giờ thuộc một phiên.
- **Không rõ phiên** thì mỗi sự kiện đứng riêng. Engine không ghép theo thời gian hoặc IP, vì có thể ghép nhầm hai workload dùng chung role.
- **Ngày UTC cố định** giúp kết quả không phụ thuộc thứ tự sự kiện đến. Đổi lại, một chuỗi hoạt động qua nửa đêm UTC bị tách thành hai sự cố.

## Pseudocode

```text
detect(dataset):
    chuẩn_hóa(các sự kiện chưa xử lý)
    T ← tín hiệu hiện hành sau khi phân tích dataset

    với mỗi sự kiện e có tín hiệu khớp:
        f ← facet(tín hiệu của e, kết quả của e)
        nếu f = insufficient: đưa vào cảnh báo thiếu dữ liệu của danh tính
        ngược lại:
            nhóm ← (danh tính, phiên, ngày UTC) nếu rõ phiên, ngược lại (e)
            đưa e vào cảnh báo có khóa (nhóm, f, API, nhóm tài nguyên)

    với mỗi cảnh báo a:
        K ← khía cạnh của mọi tín hiệu trong nhóm của a
        nếu quyền của role đổi trong 24 giờ trước a: thêm permission_change vào K
        nếu a.facet = scope và K ∩ {origin, volume, permission_change} ≠ ∅:
            a.loại ← suspected_nhi_abuse
        nếu a.facet = context và có yêu cầu thành công và |K − {origin}| ≥ 2:
            a.loại ← suspected_nhi_abuse
        ngược lại: a.loại ← loại gốc của facet
        a.ưu_tiên ← bảng ưu tiên(a.loại, action, K)
        a.bằng_chứng ← thực tế, kỳ vọng, tín hiệu, tương quan, nguồn dữ liệu, giới hạn

    lưu(cảnh báo):
        chưa có khóa: tạo mới, trạng thái open
        nội dung không đổi: bỏ qua
        nội dung đổi: tăng revision, ghi lịch sử
            nếu đang closed và có sự kiện mới hoặc loại nặng hơn: mở lại
    cảnh báo cũ không còn căn cứ: is_current ← false, giữ nguyên trạng thái
```

## Truy ngược một cảnh báo

| Câu hỏi | Trường |
| --- | --- |
| Danh tính nào? | evidence.identity |
| Sự kiện nào? | evidence.actual.event_ids và GET /alerts/{id}/events, kèm source_ref và SHA-256 của bản ghi gốc |
| Đã làm gì? | evidence.actual: API, action, kết quả, tài nguyên, nguồn, công cụ |
| Đáng lẽ được làm gì? | evidence.expected: hồ sơ và baseline cùng phiên bản |
| Vì sao có loại và ưu tiên này? | evidence.classification_reason, priority_reason, correlation |
| Dữ liệu từ đâu? | evidence.dataset (gồm data_status), actual.data_sources, policy_versions |
| Kết luận yếu ở đâu? | limitations |
| Nên làm gì? | recommendations, chỉ dành cho con người |

Nếu AWS cho phép một thao tác mà policy đã chụp không khai báo, cảnh báo ghi giới hạn policy_contradicts_outcome. Nguyên nhân có thể là policy đã đổi hoặc quyền đến từ resource-based policy.

## Xử lý cảnh báo

Trạng thái đi theo open, reviewing, closed, và có thể mở lại. Mỗi lần đổi cần lý do và revision đang xem. Khi đóng phải chọn kết luận: confirmed_abuse, legitimate, configuration_fixed hoặc inconclusive. Tên người xử lý lấy từ cấu hình máy chủ.

Kết luận legitimate không tự sửa hồ sơ hay baseline. Nếu thao tác hợp lệ, cần duyệt phiên bản hồ sơ hoặc baseline mới.

## Giới hạn

- Thay đổi quyền chỉ nối được qua tên role hoặc ARN của managed policy đã chụp. Việc thêm role vào instance profile chưa được nối.
- Thay đổi quyền hợp lệ ngay trước một thao tác mới cũng thỏa điều kiện nghi ngờ. Vì vậy phần này chỉ đóng góp mức chắc chắn low.
- Một công việc có vi phạm phạm vi lặp lại mỗi ngày sẽ tạo mỗi ngày một cảnh báo.
- Mọi tình huống kiểm thử dùng dữ liệu Synthetic. Chưa có số đo về tỷ lệ phát hiện hay cảnh báo sai.
