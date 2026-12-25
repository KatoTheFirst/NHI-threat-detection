# Mô hình đe dọa MVP

## Tài sản và ranh giới tin cậy

Bảo vệ đối tượng S3, thông tin phiên, cấu hình IAM, bằng chứng và tính toàn vẹn của hồ sơ. Xét phiên role bị dùng sai mục đích hoặc workload hợp lệ cấu hình nhầm. Cả hai có thể tạo cùng dấu hiệu.

- **Sandbox → collector**. Tách quyền lab và quyền đọc tối thiểu. Không dùng root, không lưu credential vào ứng dụng. Dùng provider chain [8](REFERENCES.md). Xem nội dung log và tên object là đầu vào không tin cậy, giới hạn kích thước, kiểm tra schema và escape khi hiển thị.
- **Worker → PostgreSQL**. Giới hạn truy cập bản gốc, chỉ lưu tham chiếu nội bộ khi đủ dùng. Tách quyền đọc API và ghi worker. Kiểm tra replay, lô lỗi và khoảng trống. Chốt thời hạn lưu và quy trình xóa trước khi nhận log thật.
- **Trình duyệt → API**. Bắt buộc xác thực và phân quyền phía máy chủ trước khi dùng dữ liệu thật. Thử truy cập trái quyền, sửa phiên bản cũ và chèn nội dung hiển thị. Ghi lịch sử xác nhận và phân loại, che ID và key nhạy cảm.
- **Trang web khác → API cục bộ**. Cookie SameSite=Strict, header bắt buộc khi ghi và danh sách tên miền của nginx chặn trang khác gọi vào API. Nội dung log chỉ được hiển thị dạng văn bản.
- **Lab → sản phẩm**. Không trao quyền tạo tài nguyên cho collector. Giới hạn bucket thử nghiệm, phê duyệt chi phí và kế hoạch dọn dẹp trước khi chạy. Không đưa bằng chứng thô vào Git.

## Quy tắc dự kiến và đối chứng

| Tình huống | Điều kiện để sinh tín hiệu | Đối chứng hoặc giới hạn |
| --- | --- | --- |
| R1. Đọc ngoài nghiệp vụ | GetObject với bucket và key đã biết nằm ngoài mọi scope đã duyệt áp dụng cho phiên | Kiểm tra đúng ranh giới prefix kể cả dấu / và phân biệt hoa thường. Hồ sơ cũ có thể thiếu nghiệp vụ mới. |
| R2. Ghi hoặc xóa ngoài nhiệm vụ | PutObject hoặc DeleteObject ngoài tổ hợp hành động và tài nguyên được duyệt | Tách AccessDenied thành yêu cầu bị từ chối. Không suy ra mất dữ liệu chỉ từ tên API. |
| R3. Sai workload | Liên kết duy nhất có bằng chứng tại thời điểm gọi, khác workload được duyệt | Kiểm tra thay instance theo kế hoạch. Nếu thiếu căn cứ quy nguồn, để Unknown. |
| R4. Hành vi mới | Hành động hoặc phạm vi mới so với lịch sử đủ mẫu và độ phủ | Đối chiếu thay đổi lịch chạy. Lịch sử có thể chứa hành vi lạm dụng. Không tự cập nhật hồ sơ được duyệt. |
| R5. Tương quan thay đổi | Management event đổi policy hoặc binding cùng role trước tín hiệu R1–R3 trong cửa sổ cấu hình | Lưu thứ tự và khoảng cách thời gian. Thay đổi đồng thời không chứng minh quan hệ nhân quả. |

R1, R2 và R3 được hiện thực bởi các tín hiệu trong [phân tích quyền và ngữ cảnh](ANALYSIS.md), R4 trong [baseline hành vi](BEHAVIOR.md), R5 trong bước tương quan của [Detection Engine](DETECTION.md).

Quy tắc cần hồ sơ phải dùng phiên bản đã xác nhận. Nếu thiếu tiền đề, trả Insufficient Evidence kèm trường thiếu. Ghi riêng trạng thái nguồn bị gián đoạn. Không cộng các dấu hiệu phụ thuộc như bằng chứng độc lập. Cảnh báo phục vụ rà soát, không kết luận tấn công hay kích hoạt sửa IAM. Không bảo đảm phân biệt phiên bị lạm dụng nếu hành vi trùng hoàn toàn với hoạt động hợp lệ.
