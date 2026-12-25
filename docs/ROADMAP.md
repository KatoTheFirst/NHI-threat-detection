# Lộ trình và điều kiện nghiệm thu

Đây là kế hoạch đề xuất. Mỗi phase chỉ bắt đầu khi chủ dự án yêu cầu. Trước khi kết thúc từng phase, thực hiện quy trình kiểm thử, rà soát và Git trong [AGENTS.md](../AGENTS.md).

| Phase | Phạm vi | Điều kiện hoàn thành |
| --- | --- | --- |
| 0 | Khởi tạo, kiến trúc và tài liệu | 12 tệp được kiểm tra, ghi nhận trạng thái Git |
| 1 | Nền tảng backend và database (hoàn thành) | Khóa phụ thuộc, Compose khởi động API và PostgreSQL, migration lên/xuống, health check và Pytest đạt. Không kết nối AWS. Khung giao diện và build TypeScript chuyển sang Phase 5 theo xác nhận của chủ dự án. |
| 2 | Collector, chuẩn hóa và inventory (hoàn thành ngoại tuyến) | Kiểm thử ngoại tuyến với Synthetic, replay, lỗi dữ liệu và liên kết mơ hồ. Mặc định tắt thu thập thật. |
| 3 | Phân tích policy, quản lý hồ sơ và ngữ cảnh (hoàn thành) | Có kiểm thử điều kiện chưa hỗ trợ, phiên bản, phê duyệt và phân quyền |
| 4 | Baseline hành vi và phát hiện khác thường (hoàn thành) | Ca dương, âm, thiếu bằng chứng, đến muộn và chống trùng cho từng quy tắc. Alert Manager và quy tắc tương quan R5 không thuộc yêu cầu Phase 4 đã giao, cần xếp vào phase sau. |
| 5 | API và dashboard, gồm khung giao diện React | Build TypeScript đạt, kiểm thử hợp đồng, quyền truy cập, che dữ liệu và truy vết bằng chứng từ giao diện |
| 6 | Lab sandbox và đánh giá | Đối chiếu ca đã được duyệt, phân tách nguồn, lưu bằng chứng riêng, kiểm tra dọn dẹp và ghi giới hạn |

Trước Phase 6 cần xác nhận sandbox, Region, các quyền tách biệt, phạm vi log và lưu trữ, ngân sách, thời gian chạy và kế hoạch thu hồi tài nguyên lab. Nếu chưa được phép, dừng trước thao tác AWS.
