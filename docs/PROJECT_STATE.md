# Trạng thái dự án

## Phase 0 — Hoàn thành thiết kế

- Chốt phạm vi role EC2, phiên STS và ba thao tác S3. Chọn backend Python chia module, worker theo lô, PostgreSQL, API và React. Giữ riêng quan sát, suy luận và hồ sơ được duyệt.
- Chưa triển khai module nào trong 12 module. Chưa chạy AWS, chưa có kết quả thực nghiệm hoặc dữ liệu AWS-Verified.
- Đã kiểm tra 12 tệp, 25 liên kết nội bộ, khối mã Markdown, mẫu nhạy cảm, git diff --check và tám tình huống git check-ignore. npm và pip đều giải được phụ thuộc ở chế độ dry-run (pip nhắm CPython 3.12 Windows x64). Chưa có mã để chạy Pytest hay kiểm thử tích hợp.
- Còn mở việc khóa môi trường, phương thức xác thực, ngưỡng baseline, thời gian lưu, selector và ngân sách lab. Không dùng cấu hình thật trong Git.

## Điểm bắt đầu phiên sau

Đọc [quy tắc](../AGENTS.md), [đặc tả](PROJECT_SPEC.md), [kiến trúc](ARCHITECTURE.md), [mô hình đe dọa](THREAT_MODEL.md) và [lộ trình](ROADMAP.md). Xem [nguồn](REFERENCES.md), [ghi chú báo cáo](REPORT_NOTES.md) và [nhật ký](../CHANGELOG.md) khi liên quan.

Phase tiếp theo là Phase 1, chỉ bắt đầu theo yêu cầu mới. Chuẩn bị Python 3.12, Node.js 24 LTS và Docker có Compose cho môi trường cục bộ. Không cần tài khoản AWS.

## Commit và push

Đã commit 12 tệp tại 8594740 và push lên main từ mốc a7ad66d. Đã đối chiếu refs/heads/main trên GitHub với commit cục bộ. Bản cập nhật trạng thái này ghi lại kết quả kiểm tra sau lần push đó.
