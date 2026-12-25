# Nhật ký thay đổi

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
