# Giới hạn đã biết

## Bằng chứng

- Chưa có dữ liệu AWS-Verified. Mọi đánh giá phát hiện dùng dữ liệu Synthetic.
- Lab AWS đã có script nhưng chưa chạy. Chưa biết CloudTrail có ghi inScopeOf cho credential của EC2 hay không. Nếu không, phát hiện sai workload (X03) không hoạt động trên AWS.
- Bộ kịch bản do chính nhóm phát triển viết, chưa có người ngoài đánh giá.

## Phát hiện

| Giới hạn | Bằng chứng |
| --- | --- |
| Không phát hiện được lạm dụng giống hệt hoạt động hợp lệ | X04 |
| Không phát hiện được hoạt động rất chậm dưới ngưỡng | B04 |
| Thay đổi hợp lệ gây báo nhầm tới khi hồ sơ và baseline được cập nhật | N05 đến N10 |
| Duyệt hồ sơ mới không cập nhật baseline, nên việc đã duyệt vẫn bị báo là mới | N09 |
| Lạm dụng nằm trong phạm vi chỉ được xếp ưu tiên thấp | B01, B02, B03 |
| Dùng credential từ mạng lạ có thể chỉ được xếp ưu tiên thấp, dù nhiều khía cạnh cùng đổi | X01, X02 |
| Ưu tiên của quyền dư thừa xét ở cấp danh tính, chưa kiểm tra vi phạm có dùng đúng quyền đó hay không | `_finish` trong correlate.py |
| Nếu giai đoạn học đã có lạm dụng không vượt hồ sơ, nó được học như bình thường | [Baseline hành vi](BEHAVIOR.md) |
| Hoạt động qua nửa đêm UTC bị tách thành hai sự cố | [Detection Engine](DETECTION.md) |
| Ngưỡng và quy tắc ưu tiên chưa hiệu chỉnh trên dữ liệu thật | |

## Phạm vi

- Chỉ ba nhóm thao tác S3 trên object và ListBucket, chỉ role của EC2, một account.
- Quyền khai báo không phải quyền hiệu lực: chưa xét SCP, RCP, resource-based policy và session policy.
- IP và user agent có thể bị giả mạo hoặc thay đổi hợp lệ.

## Sản phẩm

- Chỉ dành cho máy cục bộ. Chưa có HTTPS, nhiều người dùng hay giới hạn số lần đăng nhập sai. Token phải dài ít nhất 32 ký tự.
- Tài liệu API ở cổng 8000 (`/docs`) xem được mà không cần đăng nhập, nhưng chỉ mở trên máy cục bộ và không chứa dữ liệu.
- Backend không tự giới hạn kích thước yêu cầu JSON. nginx giới hạn 1 MB cho đường đi qua dashboard.
- Mỗi lần phát hiện đánh giá lại cả dataset, nên thời gian tăng theo số sự kiện.
- Database chứa ARN, IP và tên object, chưa có cơ chế tự xóa.
- Mới kiểm tra trên Docker Desktop cho Windows và Microsoft Edge. Chưa có CI.
