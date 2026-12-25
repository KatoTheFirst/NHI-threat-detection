# Đặc tả MVP

Câu hỏi đánh giá là liệu có thể giải thích được vì sao một thao tác S3 của phiên role EC2 cần được xem xét khi đối chiếu với workload, nghiệp vụ và hành vi trước đó.

## Biên hệ thống

- Một sandbox AWS được duyệt, một Region thu thập được cấu hình, role gắn với workload EC2 qua instance profile, phiên STS và policy IAM liên quan. Đối chiếu CloudTrail Management Events về thay đổi role, profile và policy với S3 Data Events cho GetObject, PutObject và DeleteObject. Các API khác không thuộc tiêu chí phát hiện.
- Không mở rộng sang mọi dịch vụ AWS, đa đám mây, Kubernetes hay AI Agent. Không tự khắc phục, không đánh giá toàn bộ quyền hiệu lực, không cam kết thời gian thực.
- Người vận hành xem tình trạng thu thập và bằng chứng. Quản trị viên xác nhận hồ sơ. Người phân tích xem và phân loại cảnh báo. Người vận hành lab dùng quyền riêng.

## Hợp đồng bằng chứng

| Nguồn | Dữ liệu | Giới hạn |
| --- | --- | --- |
| AWS | Snapshot role, profile, instance, policy và trường sự kiện thực nhận | Snapshot hiện tại không chứng minh liên kết trong quá khứ. Thiếu log không chứng minh không hoạt động. |
| Phần mềm suy luận | Ứng viên workload, hành động thường gặp, prefix mới, sai lệch và lý do | Ghi phiên bản thuật toán, cửa sổ, độ phủ và tham chiếu nguồn. Không tự phê duyệt. |
| Quản trị viên | Mục đích, workload, cặp hành động và phạm vi bucket/prefix, giới hạn thời gian UTC nếu có | Xác nhận theo phiên bản và thời điểm hiệu lực. Không lấy tag hoặc tần suất thay cho xác nhận. |

Synthetic dùng fixture tự tạo. Simulated dùng kết quả mô phỏng. AWS-Verified đòi hỏi đối chiếu sự kiện với bản ghi sandbox và lưu tham chiếu kiểm chứng riêng. Tách tập dữ liệu và phép đo. Bản ghi chờ xác minh không được gắn AWS-Verified.

## Nghiệm thu dự kiến

1. Nhập lại cùng lô không tăng số sự kiện hoặc cảnh báo. Sự kiện đến muộn được đánh giá theo thời điểm phát sinh. Bản ghi thiếu trường phải được thống kê.
2. Với cùng role, kiểm tra hai phiên và hai workload khả dĩ. Khi không đủ dữ liệu, trả Unknown cho liên kết, không gán nhầm instance.
3. Hồ sơ cho phép đọc một prefix. Kiểm tra đọc đúng phạm vi, đọc ngoài phạm vi, ghi và xóa chưa được duyệt. Phân biệt yêu cầu bị từ chối với thao tác quan sát thấy thành công.
4. Khi thiếu profile, mất độ phủ hoặc chưa đủ lịch sử, từng phép kiểm tra liên quan trả Insufficient Evidence. Phép kiểm tra độc lập vẫn có thể đưa ra kết quả.
5. Dashboard truy ngược được từ cảnh báo tới phiên, bằng chứng đã che dữ liệu, hồ sơ, phiên bản quy tắc và lý do. Xử lý cảnh báo giữ lịch sử.
6. Mỗi module có kiểm thử. Lab so khớp kỳ vọng đặt trước với kết quả từng ca, báo cáo số ca đúng, cảnh báo sai, bỏ sót và thiếu dữ liệu riêng theo nguồn. Chỉ tính tỷ lệ khi mẫu số khác 0.

## Nền tảng dự kiến

| Thành phần | Phiên bản chọn |
| --- | --- |
| Runtime và API | Python 3.12.x, FastAPI 0.168.4, Boto3 1.45.8 |
| Lưu trữ | PostgreSQL 17.12, SQLAlchemy 2.1.10, psycopg 3.3.11, Alembic 1.20.1 |
| Giao diện | Node.js 24 LTS, React và React DOM 19.2.9, TypeScript 5.9.3, Vite 8.4.6, nginx 1.29 |
| Công cụ | Docker Compose 5.8.1, Pytest 9.2.0 |

Phase 1 đã khóa và kiểm thử tích hợp Python 3.12.16, FastAPI, PostgreSQL, SQLAlchemy, psycopg, Alembic và Pytest đúng phiên bản trên, với Docker Compose 5.6.1. Phase 6 dùng React 19.2.9 thay cho 19.2.4 vì React Router cần bản vá mới hơn.

Đã đối chiếu các dòng runtime và metadata gói phát hành trong [nguồn tham khảo](REFERENCES.md). Đây là lựa chọn thiết kế. Chỉ xác nhận tương thích cho phần đã kiểm thử tích hợp.
