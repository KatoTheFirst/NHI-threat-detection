# Quy tắc làm việc cho mọi phiên

## Quy tắc triển khai

- Chỉ thực hiện phase được yêu cầu trong phiên hiện tại.
- Không tự động chuyển sang phase tiếp theo.
- Đọc AGENTS.md, docs/PROJECT_STATE.md và tài liệu liên quan trước khi thực hiện.
- Không đọc hoặc nạp toàn bộ repository nếu không cần thiết.
- Không viết lại module đã hoạt động nếu không có lý do kỹ thuật.
- Ưu tiên code đơn giản, modular, có thể giải thích trong báo cáo.
- Mọi module cốt lõi phải có kiểm thử.
- Không sử dụng chức năng giả hoặc dữ liệu giả rồi tuyên bố đã triển khai thật.
- Không tạo kết quả thực nghiệm, log, hình ảnh hoặc số liệu không có thật.
- Phân biệt rõ Synthetic, Simulated và AWS-Verified.
- Không bịa tài liệu tham khảo.
- Các nhận định kỹ thuật về AWS phải được đối chiếu với tài liệu chính thức.
- Không suy luận rằng hành vi bất thường chắc chắn là tấn công.
- Nếu thiếu dữ liệu để kết luận, trả về Unknown hoặc Insufficient Evidence.

## Quy tắc bảo mật

- Chỉ thực nghiệm trên AWS sandbox được chủ dự án cho phép.
- Không sử dụng tài khoản, dữ liệu hoặc hệ thống thật của doanh nghiệp.
- Không sử dụng root credential.
- Không yêu cầu chủ dự án cung cấp AWS Access Key hoặc Secret Key trực tiếp trong hội thoại.
- Sử dụng AWS credential provider chain, AWS profile hoặc role được cấp quyền phù hợp.
- Tách quyền vận hành lab khỏi quyền chỉ đọc của sản phẩm.
- Không tự động sửa chính sách IAM hoặc thu hồi credential trong MVP.
- Không tạo tài nguyên AWS phát sinh chi phí khi chưa thông báo và được chủ dự án chấp thuận.
- Không đưa credential, thông tin cá nhân, báo cáo gốc, AWS account ID hoặc log nhạy cảm lên GitHub.
- Chuẩn bị .gitignore và .env.example trước khi commit.

## Quy tắc GitHub

Repository chính thức:

https://github.com/KatoTheFirst/NHI-threat-detection

Sau mỗi phase:

1. Kiểm tra git status, remote và nhánh đang sử dụng.
2. Không ghi đè lịch sử commit hoặc nội dung có sẵn.
3. Chạy các kiểm thử liên quan.
4. Kiểm tra thay đổi và loại bỏ thông tin nhạy cảm.
5. Cập nhật PROJECT_STATE.md và CHANGELOG.md.
6. Commit các thay đổi hợp lệ với thông điệp rõ ràng.
7. Push lên nhánh đã thống nhất của repository.

Không push thay đổi chưa kiểm tra, tính năng đang lỗi hoặc thông tin nhạy cảm. Nếu không có quyền push, báo cáo chính xác trạng thái và cung cấp lệnh để chủ dự án thực hiện.

## Quy tắc tiết kiệm token

- Chỉ đọc các file cần thiết.
- Không in toàn bộ file dài vào hội thoại.
- Lưu ngữ cảnh kỹ thuật vào tài liệu dự án thay vì lặp lại trong câu trả lời.
- Không thực hiện refactor ngoài phạm vi.
- Báo cáo kết quả ngắn gọn.
- Không lặp lại toàn bộ yêu cầu ở mỗi phase.


## Cách áp dụng

- Bắt đầu từ [trạng thái](docs/PROJECT_STATE.md), đối chiếu [lộ trình](docs/ROADMAP.md) với yêu cầu hiện tại. Dừng sau khi báo cáo kết quả phase và điều kiện chuyển tiếp.
- Synthetic là dữ liệu tự tạo để kiểm thử. Simulated là đầu ra của mô phỏng. AWS-Verified cần bằng chứng đối chiếu từ sandbox được phép. Giữ nhãn khi tổng hợp, tách riêng từng nguồn.
- Không xem lịch sử truy cập là xác nhận mục đích nghiệp vụ. Ghi nguồn AWS tại [tài liệu tham khảo](docs/REFERENCES.md).
- Kiểm tra cả metadata tác giả commit. Chỉ stage các đường dẫn đã rà soát. Không force push.
