# Nhật ký thay đổi

## Phase 9 — Kiểm thử và đánh giá

- Thêm bộ so sánh ba phương án trên 36 kịch bản Synthetic, nhãn viết trước khi chạy.
- Thêm kiểm thử bảo mật ứng dụng, kiểm tra bảo mật lúc chạy và đo độ trễ.
- Sửa hai lỗi API trả 500 khi nhận ký tự NUL hoặc Unicode không hợp lệ.
- Thêm kế hoạch kiểm thử, kết quả, danh mục bằng chứng, giới hạn và ảnh dashboard cho báo cáo.
- Ca kiểm thử trên AWS chưa chạy.

## Phase 8 — Lab thực nghiệm AWS (chưa chạy)

- Thêm CloudFormation template và script tạo, chạy, chấm, lưu bằng chứng, dọn lab.
- Thêm tám ca kiểm thử với kỳ vọng viết trước khi chạy. Mọi ca đang là NOT_RUN.
- Thêm ước tính chi phí từ AWS Price List, lịch chạy và danh sách ảnh cần chụp.
- Chưa tạo tài nguyên AWS nào.

## Phase 7 — Tích hợp hệ thống

- Khởi động toàn bộ sản phẩm bằng một lệnh Compose, có health check và giới hạn dung lượng log cho mọi dịch vụ.
- Thêm Demo Mode và AWS Live Mode với hai database tách biệt.
- Thêm dịch vụ nền tự nhập tệp, tự phát hiện khi có dữ liệu mới, và dịch vụ thu thập AWS theo lịch có backoff.
- Thêm kiểm tra cấu hình khi khởi động và lệnh check-config.
- Dashboard hiện trạng thái xử lý nền, chế độ đang chạy và lần thu thập của từng sự kiện.
- Thêm kiểm thử tích hợp trên stack thật và bốn hướng dẫn. Thêm migration 0007.
- Dataset Synthetic nay chỉ tạo được ở Demo Mode.

## Phase 6 — Dashboard

- Thêm giao diện React và TypeScript: tổng quan, danh tính, cảnh báo, hồ sơ nghiệp vụ, hồ sơ hành vi, cài đặt và xem log gốc.
- Thêm đăng nhập bằng cookie httpOnly, chống CSRF, nginx cùng origin với API.
- Thêm API tổng quan, sự kiện, policy, hành vi, thu thập, cài đặt và migration 0006.
- Thêm lệnh demo tạo dataset Synthetic chạy qua pipeline thật.
- Thêm kiểm thử giao diện và kiểm thử luồng người dùng trên trình duyệt thật.

## Phase 5 — Detection Engine

- Thêm luồng phát hiện từ sự kiện thô tới cảnh báo, chạy bằng lệnh detect.
- Thêm phân loại theo điều kiện gồm sáu loại được yêu cầu và loại attempted_scope_violation cho yêu cầu không thành công.
- Thêm tương quan theo phiên STS, ngày UTC và thay đổi quyền trong 24 giờ trước đó.
- Thêm cảnh báo có bằng chứng, giới hạn, khuyến nghị, chống trùng, gom sự cố và lịch sử xử lý.
- Thêm API tín hiệu, cảnh báo, sự cố, chi tiết danh tính và migration 0005.

## Phase 4 — Baseline hành vi và phát hiện khác thường

- Thêm baseline có phiên bản theo từng role và workload, dựng từ giai đoạn học được chọn và phải được duyệt.
- Thêm phát hiện tính mới cho API, tài nguyên, nguồn mạng, công cụ và phát hiện tần suất bằng Median/MAD.
- Thêm tín hiệu NewAPI, NewResource, NewSource, NewClient, UnusualRequestFrequency, InsufficientBaseline.
- Loại sự kiện đang bị gắn tín hiệu khỏi dữ liệu học, trừ khi được chấp nhận kèm lý do.
- Bỏ service-linked role của AWS khỏi phân tích. Giảm số truy vấn khi chuẩn hóa và phân tích.
- Thêm migration 0004, API baseline, fixture hành vi có nhãn và tài liệu thuật toán.

## Phase 3 — Phân tích quyền và ngữ cảnh nghiệp vụ

- Thêm bộ phân tích policy cho sáu action S3, có wildcard, explicit deny, một phần Condition và permissions boundary. Phần ngoài phạm vi trả Unknown.
- Thêm hồ sơ nghiệp vụ có phiên bản, duyệt, thu hồi, nhập YAML hoặc JSON và gợi ý từ dữ liệu quan sát.
- Thêm API quản trị dùng bearer token cho identity, quyền và hồ sơ.
- Thêm đối chiếu workload, mạng, user agent và sáu loại tín hiệu kèm bằng chứng, mức chắc chắn, giới hạn.
- Kiểm chứng chỉ đọc phần IAM và EC2 trên sandbox. CloudTrail chưa được kiểm chứng.
- Thêm migration 0003 và các lệnh profile-import, analyze, signals.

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
