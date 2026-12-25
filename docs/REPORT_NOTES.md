# Ghi chú biên soạn báo cáo

Đã khảo sát tệp Word được đính kèm (tên không có hậu tố “(2)”). Bản gốc lưu riêng. Chỉ ghi cấu trúc và thông số trình bày vào Git.

## Khung bản gốc và hướng chuyển đổi

Giữ thứ tự bìa, mục lục, lời cảm ơn, năm chương, tài liệu tham khảo và phụ lục. Ở bản Word riêng, có thể giữ mẫu bìa, thông tin sinh viên và cán bộ hướng dẫn, lời cảm ơn sau khi kiểm tra lại chức danh, thời gian và tên đề tài.

| Chương | Cách dùng cho đề tài mới |
| --- | --- |
| 1. Giới thiệu chung | Có thể dùng lại 1.1 về đơn vị và vị trí thực tập, 1.2 về công việc. Kiểm tra nội dung nào thực sự thuộc kỳ thực tập này. |
| 2. Bài toán và yêu cầu | Nêu tình huống một role có thể truy cập nhiều prefix, phạm vi công việc được duyệt, tiêu chí nghiệm thu và giới hạn đánh giá. |
| 3. Cơ sở lý thuyết và phương pháp | Viết mới về role, phiên, bằng chứng CloudTrail và cách phân biệt quyền, hành vi, ý định. |
| 4. Thiết kế môi trường và triển khai | Trình bày kiến trúc, cấu hình tái lập, từng kịch bản và cách đối chiếu bằng chứng sau khi triển khai. |
| 5. Kết quả đạt được và hướng phát triển | Tách kết quả theo nguồn, phân tích sai số, kỹ năng đạt được, giới hạn, hướng phát triển và kết luận. |

Dùng tài liệu tham khảo đã kiểm tra. Phụ lục mới dành cho cấu hình đã ẩn thông tin và ca kiểm thử có thể tái lập. Không chuyển kỹ thuật, hình, kết quả hoặc kết luận của đề tài cũ sang đề tài này.

## Trình bày

- A4 dọc, lề trái khoảng 3 cm, phải 2,2 cm, trên 2,3 cm, dưới 2,2 cm. Normal dùng Times New Roman 14 pt, căn đều.
- Heading 1 và 2 lần lượt 17 và 15 pt. Đánh số phân cấp 1, 1.1, 1.1.1. Mục lục bản cũ hiển thị hai cấp.
- Caption căn giữa 11,5 pt. Giữ kiểu riêng cho trích đoạn mã (Codeexcerpt) và ghi chú nhỏ (Smallnote). Cập nhật mục lục và tham chiếu sau khi dàn trang.
- Trình bày theo trình tự tình huống, yêu cầu, phương pháp, bằng chứng và giới hạn. Với mỗi thử nghiệm, ghi trước kỳ vọng, sau đó mới điền quan sát, nhãn nguồn và nhận xét.

## Nguyên liệu cho từng chương

| Chương | Lấy từ |
| --- | --- |
| 2. Bài toán và yêu cầu | [Đặc tả](PROJECT_SPEC.md), [mô hình đe dọa](THREAT_MODEL.md) |
| 3. Cơ sở lý thuyết và phương pháp | [Phân tích quyền](ANALYSIS.md), [baseline hành vi](BEHAVIOR.md), [Detection Engine](DETECTION.md), [tài liệu tham khảo](REFERENCES.md) |
| 4. Thiết kế và triển khai | [Kiến trúc](ARCHITECTURE.md), [nguồn dữ liệu](DATA_SOURCES.md), [lab](LAB.md), [kế hoạch kiểm thử](TEST_PLAN.md) |
| 5. Kết quả và hướng phát triển | [Kết quả thực nghiệm](EXPERIMENTAL_RESULTS.md), [kết quả kiểm thử](TEST_RESULTS.md), [giới hạn](KNOWN_LIMITATIONS.md) |

## Bảng và sơ đồ

| Mã | Nội dung | Nguồn |
| --- | --- | --- |
| Sơ đồ 1 | Kiến trúc triển khai | [Kiến trúc, Phase 7](ARCHITECTURE.md#đã-triển-khai-ở-phase-7) |
| Sơ đồ 2 | Luồng phát hiện | [Detection Engine](DETECTION.md#luồng-xử-lý) |
| Sơ đồ 3 | Thiết kế lab | [Lab](LAB.md#thiết-kế) |
| Bảng 1 | Ba loại quyền | [Phân tích quyền](ANALYSIS.md#ba-loại-quyền) |
| Bảng 2 | Quy tắc phân loại và ưu tiên | [Detection Engine](DETECTION.md#phân-loại) |
| Bảng 3 | So sánh ba phương án | [Kết quả thực nghiệm](EXPERIMENTAL_RESULTS.md#so-sánh-ba-phương-án) |
| Bảng 4 | Trường hợp sai và nguyên nhân | [Kết quả thực nghiệm](EXPERIMENTAL_RESULTS.md#trường-hợp-sai-của-phương-án-c) |
| Bảng 5 | Kiểm thử phần mềm và độ trễ | [Kết quả kiểm thử](TEST_RESULTS.md) |

## Hình ảnh

Các ảnh dưới đây chụp từ dashboard thật ở Demo Mode. Khi đưa vào báo cáo, giữ dải sọc Synthetic trong khung hình và ghi "dữ liệu Synthetic" trong caption.

| Hình | Tệp |
| --- | --- |
| Tổng quan | [synthetic-overview.png](images/synthetic-overview.png) |
| Danh sách cảnh báo | [synthetic-alerts.png](images/synthetic-alerts.png) |
| Chi tiết một cảnh báo nghi ngờ lạm dụng | [synthetic-alerts-detail.png](images/synthetic-alerts-detail.png) |
| Chi tiết danh tính | [synthetic-identities-detail.png](images/synthetic-identities-detail.png) |
| Expected so với declared | [synthetic-profiles-detail.png](images/synthetic-profiles-detail.png) |
| Baseline so với hiện tại | [synthetic-behavior-detail.png](images/synthetic-behavior-detail.png) |
| Cài đặt | [synthetic-settings.png](images/synthetic-settings.png) |
| Giao diện điện thoại | [synthetic-phone-overview.png](images/synthetic-phone-overview.png) |

Ảnh AWS Console chưa có, xem [danh sách trong tài liệu lab](LAB.md#ảnh-cần-chụp).

## Cách diễn đạt

| Nên viết | Không viết |
| --- | --- |
| Trên 27 kịch bản Synthetic do nhóm tự xây dựng, phương án C... | Hệ thống phát hiện được ...% tấn công |
| C không giảm báo nhầm ở mức gắn cờ, lợi ích chính là xếp ưu tiên | Phương án kết hợp vượt trội |
| Cảnh báo nghi ngờ cần con người xác minh | Hệ thống xác định kẻ tấn công |
| Ca lab chưa được thực hiện | Đã kiểm chứng trên AWS |

Nêu các ca bỏ sót (B04, X04) và báo nhầm (N05 đến N10, N12) trong phần bàn luận, không để riêng ở phụ lục.
