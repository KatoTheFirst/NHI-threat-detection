# Nhật ký thay đổi

## Phase 2 — Thu thập và chuẩn hóa dữ liệu AWS

- Thêm bộ thu thập IAM và EC2 chỉ đọc, lưu lịch sử quan hệ instance, instance profile và role theo từng lần chụp.
- Thêm import CloudTrail JSON, JSON.GZ và thu thập định kỳ từ S3 với checkpoint, cửa sổ nhìn lại, chống trùng và báo cáo tình trạng.
- Thêm bộ chuẩn hóa có ánh xạ IAM action cho các API được hỗ trợ, liên kết phiên STS với role, ghi lý do cho mọi trường chưa biết.
- Che token và access key trước khi lưu sự kiện.
- Thêm migration 0002, lệnh thu thập, hướng dẫn kết nối AWS và bảng nguồn dữ liệu.
- Chưa kiểm chứng với AWS thật.

## Phase 1 — Nền tảng backend và database

- Thêm backend FastAPI với cấu hình từ môi trường, log JSON kèm request ID, định dạng lỗi thống nhất và hai health check.
- Thêm schema PostgreSQL 13 bảng cùng migration 0001, tách dữ liệu theo dataset và trạng thái kiểm chứng.
- Thêm tiếp nhận sự kiện thô có kiểm tra đầu vào, chống trùng theo account và event ID, thống kê trùng, xung đột và bị loại.
- Thêm Docker Compose, phụ thuộc khóa hash, fixture Synthetic và bộ kiểm thử trên PostgreSQL thật.
- Chưa có thuật toán phát hiện, thu thập AWS, xác thực hoặc giao diện.

## Phase 0 — Khởi tạo và thiết kế

- Bổ sung quy tắc làm việc, mẫu biến môi trường và danh sách loại trừ Git.
- Xác định phạm vi MVP, ranh giới 12 module, luồng dữ liệu, schema, API dự kiến và mô hình đe dọa.
- Ghi nhận lộ trình, cách kiểm chứng và quy cách báo cáo. Chưa triển khai chức năng hoặc thực nghiệm AWS.
