# Phân tích quyền và ngữ cảnh

Số trong ngoặc vuông trỏ tới [tài liệu tham khảo](REFERENCES.md).

## Ba loại quyền

| Loại | Nguồn | Trả lời câu hỏi |
| --- | --- | --- |
| Khai báo (declared) | Policy gắn với role và permissions boundary đã chụp | Policy viết gì? |
| Nghiệp vụ (expected) | Hồ sơ đã được người có thẩm quyền duyệt | Công việc cần gì? |
| Quan sát (observed) | outcome trong CloudTrail | AWS đã cho phép hoặc từ chối gì? |

API trả ba phần riêng, không gộp. Phần khai báo **không phải quyền hiệu lực**. Hệ thống không thu thập SCP, RCP, resource-based policy và session policy, nên completeness cao nhất là `partial`. Resource-based policy có thể cho phép điều mà policy của role không khai báo, nên `not_declared` không có nghĩa là bị chặn. Kết quả thật chỉ lấy từ sự kiện CloudTrail. IAM policy simulator chưa được dùng, vì AWS cũng lưu ý kết quả mô phỏng có thể khác môi trường thật [21].

## Phạm vi của Permission Analyzer

| Thành phần | Hỗ trợ | Ngoài phạm vi |
| --- | --- | --- |
| Action, NotAction | Sáu action: GetObject, GetObjectVersion, PutObject, DeleteObject, DeleteObjectVersion, ListBucket. Có `*`, `?`, không phân biệt hoa thường [18] | Action khác: unknown |
| Resource, NotResource | `*`, `?` theo từng đoạn ARN, phân biệt hoa thường | Biến như `${aws:userid}`: unknown |
| Condition | StringEquals, StringLike, ArnEquals, ArnLike, IpAddress, các dạng phủ định và IfExists. Khóa aws:SourceIp, aws:SourceVpce, aws:PrincipalArn | Operator hoặc khóa khác: unknown |
| Explicit Deny | Thắng mọi Allow, kể cả Deny trong boundary | |
| Permissions boundary | Giao với policy của role. Không tự cấp quyền [20] | Không đọc được: unknown |

Với một yêu cầu cụ thể, kết quả là declared_allow, declared_deny, not_declared hoặc unknown. Nếu có policy không đọc được, câu lệnh hỏng hoặc Deny kèm điều kiện chưa xét được, kết quả là unknown chứ không phải allow. aws:SourceIp được coi là vắng mặt khi yêu cầu đi qua VPC endpoint [19]. Mọi khóa không suy được từ sự kiện đều là chưa biết.

### Tìm quyền dư thừa

Mỗi câu lệnh Allow được đổi thành vùng (action, mẫu tài nguyên), giao với boundary, trừ Deny, rồi so với từng dòng phạm vi trong hồ sơ. Vùng không nằm trọn trong một dòng nào là dư thừa. Phép so dùng phần cố định trước ký tự đại diện đầu tiên. Khi hai mẫu chỉ giao một phần, vùng được giữ lại và ghi chú là chưa chắc chắn.

## Hồ sơ nghiệp vụ

Xem [tệp mẫu](../backend/tests/fixtures/synthetic_profile.yaml). Bucket và prefix được so từng ký tự, phân biệt hoa thường. Prefix không có dấu `/` cuối sẽ khớp cả thư mục có tên dài hơn. Giờ và workload phải đúng trên cùng một dòng phạm vi.

Gợi ý dùng ba nguồn: thao tác thành công đã quan sát, quyền khai báo hẹp và chắc chắn, workload trong lần chụp gần nhất. Yêu cầu bị từ chối và quyền dùng wildcard rộng không được đưa vào. Nguồn của từng dòng nằm trong suggestion_basis. Bản gợi ý luôn là draft với purpose trống, nên không thể duyệt trước khi có người điền mục đích.

## Tín hiệu

Tín hiệu dựa trên lịch sử nằm trong [baseline hành vi](BEHAVIOR.md).

| Tín hiệu | Nhóm | Điều kiện | Mức chắc chắn |
| --- | --- | --- | --- |
| ExcessiveDeclaredPermission | configuration | Vùng khai báo vượt phạm vi đã duyệt | high. medium nếu chỉ có vùng chưa chắc chắn hoặc còn policy chưa phân tích được |
| ActionOutsideBusinessScope | activity | Action không có trong hồ sơ, hoặc ngoài khung giờ được duyệt | high. medium nếu hồ sơ được duyệt sau sự kiện |
| ResourceOutsideBusinessScope | activity | Action có trong hồ sơ nhưng tài nguyên hoặc workload của dòng phạm vi không khớp | Như trên |
| UnexpectedNetworkContext | context | IP hoặc VPC endpoint không thuộc danh sách đã khai báo | medium với endpoint, low với IP |
| UnmappedWorkload | context | Không gán được workload (result là unknown), hoặc credential được cấp cho instance ngoài hồ sơ (match) | medium khi match |
| InsufficientContext | context | Thiếu dữ liệu để thực hiện một phép kiểm tra | Không có |

- Mức chắc chắn nói về chính nhận định, ví dụ "action này không có trong hồ sơ". Nó không phải xác suất bị tấn công.
- Mỗi tín hiệu có evidence (event ID, identity ARN, phiên bản policy và hồ sơ, ngữ cảnh), reasons và limitations.
- Tín hiệu activity ghi rõ yêu cầu thành công hay bị từ chối.
- Hồ sơ được chọn theo thời điểm sự kiện. Policy lấy từ lần chụp gần nhất trước sự kiện. Nếu chỉ có bản chụp sau đó, limitations sẽ ghi rõ.

### Giới hạn về nguồn gốc

- IP có thể thay đổi do NAT, proxy hoặc hạ tầng AWS. User agent do phía gọi tự khai. User agent không tạo tín hiệu, còn IP chỉ tạo tín hiệu mức low.
- IP trùng với địa chỉ của một instance chỉ được ghi trong evidence, không dùng để gán workload.
- Tên phiên giống instance ID không đủ để gán workload. Chỉ inScopeOf trong CloudTrail được dùng, và nó cho biết nơi credential được cấp, không phải nơi gửi yêu cầu.
- Chỉ đánh giá sự kiện S3 của phiên role. IAM user và dịch vụ AWS nằm ngoài phạm vi.
- Service-linked role của AWS không được phân tích vì người dùng không quản lý chúng.
- Role chưa có hồ sơ sẽ tạo InsufficientContext cho từng sự kiện, nên số lượng có thể lớn.
