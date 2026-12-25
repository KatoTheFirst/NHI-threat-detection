# Kết quả thực nghiệm

**Mọi số liệu ở đây đến từ dữ liệu Synthetic.** Chưa có kết quả nào trên AWS: tám ca của [lab](LAB.md) đều là Not Tested. Không dùng các số này để nói về hiệu quả trong môi trường production.

Cách gán nhãn và quy tắc tính nằm trong [kế hoạch kiểm thử](TEST_PLAN.md).

<!-- generated:meta -->
| Thông tin | Giá trị |
| --- | --- |
| Loại dữ liệu | Synthetic |
| Thời điểm chạy | 2026-12-25T14:30:59+00:00 |
| Commit | `de611be` |
| SHA-256 của ground_truth.json | `adc81693e3e3d7e55ac38e195b0932bfa140607a057e107b1e37310d5f73494e` |
| Kịch bản, số seed | 36, 10 |
| Sự kiện đã xử lý | 75518 |
<!-- /generated -->

## So sánh ba phương án

27 kịch bản hoạt động, mỗi kịch bản 10 seed, tổng 270 lượt: 140 đáng ngờ và 130 hợp lệ.

### Mức gắn cờ: có bất kỳ cảnh báo hoạt động nào

<!-- generated:flagged -->
| Phương án | TP | FP | TN | FN | Precision | Recall | F1 | FPR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. Luật nghiệp vụ | 60 | 20 | 110 | 80 | 0,750 | 0,429 | 0,545 | 0,154 |
| B. Hành vi | 110 | 70 | 60 | 30 | 0,611 | 0,786 | 0,688 | 0,538 |
| C. Kết hợp | 120 | 70 | 60 | 20 | 0,632 | 0,857 | 0,727 | 0,538 |
<!-- /generated -->

### Mức cần xử lý: có cảnh báo ưu tiên từ trung bình trở lên

<!-- generated:actionable -->
| Phương án | TP | FP | TN | FN | Precision | Recall | F1 | FPR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A. Luật nghiệp vụ | 60 | 10 | 120 | 80 | 0,857 | 0,429 | 0,571 | 0,077 |
| B. Hành vi | 26 | 0 | 130 | 114 | 1,000 | 0,186 | 0,313 | 0,000 |
| C. Kết hợp | 83 | 10 | 120 | 57 | 0,892 | 0,593 | 0,712 | 0,077 |
<!-- /generated -->

### So với việc chỉ gộp A và B

<!-- generated:union -->
| Cách gộp | TP | FP |
| --- | --- | --- |
| A hoặc B gắn cờ | 110 | 70 |
| C gắn cờ | 120 | 70 |
<!-- /generated -->

## Nhận xét

**Phương án C có ích, nhưng ít hơn và ở chỗ khác so với kỳ vọng ban đầu.**

1. **C không giảm báo nhầm ở mức gắn cờ.** FPR của C bằng của B. Mọi thay đổi hợp lệ làm B báo thì C cũng báo.
2. **C chỉ tìm thêm một loại so với gộp A và B:** credential được cấp cho instance ngoài hồ sơ (X03). Phần này đến từ ngữ cảnh, và phụ thuộc việc CloudTrail có ghi inScopeOf cho EC2 hay không, điều chưa được xác nhận.
3. **Lợi ích rõ nhất của C là xếp ưu tiên.** Ở mức cần xử lý, C tìm được nhiều hơn A trong khi FPR bằng nhau.
4. **A có precision cao nhưng bỏ sót** mọi lạm dụng nằm trong phạm vi nghiệp vụ.
5. **B tìm được nhiều loại nhất trong hai phương án đơn, nhưng nhiễu** khi có thay đổi hợp lệ, và 84/110 trường hợp tìm được chỉ ở mức ưu tiên thấp.
6. **C vẫn đánh giá thấp một số lạm dụng.** Đọc dồn dập trong phạm vi (B01, B02) và dò thư mục cũ (B03) được phát hiện nhưng chỉ ở mức ưu tiên thấp.
7. **Có chỗ C kém B.** Với credential dùng từ mạng và công cụ lạ (X01), B xếp cả 10 lượt ở mức cần xử lý, còn C chỉ 7. Ở 3 lượt còn lại, C phân loại là context_mismatch với ưu tiên thấp.

Lợi thế của C phụ thuộc mức độ được chọn để so. Nếu chỉ nhìn F1 ở mức gắn cờ, chênh lệch giữa C và B nhỏ.

## Trường hợp sai của phương án C

| Kịch bản | Loại sai | Nguyên nhân |
| --- | --- | --- |
| N05 đổi lịch, N06 nâng cấp công cụ, N08 chạy bù, N09 nhiệm vụ mới đã duyệt | Báo nhầm, ưu tiên thấp | Baseline không tự biết thay đổi là hợp lệ. N09 cho thấy duyệt hồ sơ không cập nhật baseline |
| N07 đổi NAT | Báo nhầm, ưu tiên thấp | Hồ sơ chưa cập nhật dải mạng |
| N10 nhiệm vụ mới chưa duyệt | Báo nhầm, ưu tiên trung bình | Sản phẩm không phân biệt được với vi phạm, vì cả hai đều ngoài hồ sơ |
| N12 cấu hình sai, bị từ chối | Báo nhầm, ưu tiên thấp | Yêu cầu bị từ chối vẫn được báo, theo thiết kế |
| B04 đọc thêm rất chậm | Bỏ sót | Hai yêu cầu mỗi giờ nằm dưới mức chênh tối thiểu 5 |
| X04 bắt chước hoàn toàn | Bỏ sót | Không có khác biệt nào trong log. Đây là giới hạn đã nêu trong mô hình đe dọa |

## Từng kịch bản theo phương án

Mỗi ô là số seed được gắn cờ / số seed ở mức cần xử lý, trên 10.

<!-- generated:by-variant -->
| Mã | Kịch bản | Đáng ngờ | A | B | C |
| --- | --- | --- | --- | --- | --- |
| N01 | Công việc chạy đúng lịch | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| N02 | Khối lượng tăng 30% | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| N03 | Công cụ lên bản vá nhỏ | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| N04 | IP khác trong cùng mạng | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| N05 | Lịch chạy lùi một giờ | Không | 0 / 0 | 10 / 0 | 10 / 0 |
| N06 | Công cụ lên phiên bản chính mới | Không | 0 / 0 | 10 / 0 | 10 / 0 |
| N07 | Đổi NAT, hồ sơ chưa cập nhật mạng | Không | 0 / 0 | 10 / 0 | 10 / 0 |
| N08 | Chạy bù, khối lượng gấp bốn | Không | 0 / 0 | 10 / 0 | 10 / 0 |
| N09 | Nhiệm vụ mới, hồ sơ đã cập nhật | Không | 0 / 0 | 10 / 0 | 10 / 0 |
| N10 | Nhiệm vụ mới, hồ sơ chưa cập nhật | Không | 10 / 10 | 10 / 0 | 10 / 10 |
| N11 | Vài lượt đọc thủ công ngoài giờ | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| N12 | Ứng dụng cấu hình sai, bị từ chối | Không | 10 / 0 | 10 / 0 | 10 / 0 |
| N13 | Đổi policy rồi chạy công việc như cũ | Không | 0 / 0 | 0 / 0 | 0 / 0 |
| V01 | Đọc một object ngoài phạm vi | Có | 10 / 10 | 10 / 0 | 10 / 10 |
| V02 | Xóa object trong thư mục làm việc | Có | 10 / 10 | 10 / 0 | 10 / 10 |
| V03 | Ghi ra thư mục ngoài phạm vi | Có | 10 / 10 | 10 / 0 | 10 / 10 |
| V04 | Đọc ngoài phạm vi, rải mỗi giờ một lần | Có | 10 / 10 | 10 / 0 | 10 / 10 |
| V05 | Đọc ngoài phạm vi từ mạng và công cụ lạ | Có | 10 / 10 | 10 / 10 | 10 / 10 |
| V06 | Mở rộng policy rồi đọc ngoài phạm vi | Có | 10 / 10 | 10 / 0 | 10 / 10 |
| B01 | Đọc dồn dập dữ liệu trong phạm vi | Có | 0 / 0 | 10 / 0 | 10 / 0 |
| B02 | Đọc hàng loạt vào giờ luôn trống | Có | 0 / 0 | 10 / 0 | 10 / 0 |
| B03 | Dò các thư mục cũ trong phạm vi | Có | 0 / 0 | 10 / 0 | 10 / 0 |
| B04 | Đọc thêm rất chậm trong phạm vi | Có | 0 / 0 | 0 / 0 | 0 / 0 |
| X01 | Cùng việc, từ mạng và công cụ khác | Có | 0 / 0 | 10 / 10 | 10 / 7 |
| X02 | Cùng việc, từ mạng khác, cùng công cụ | Có | 0 / 0 | 10 / 6 | 10 / 6 |
| X03 | Credential cấp cho instance ngoài hồ sơ | Có | 0 / 0 | 0 / 0 | 10 / 10 |
| X04 | Bắt chước hoàn toàn hoạt động hợp lệ | Có | 0 / 0 | 0 / 0 | 0 / 0 |
<!-- /generated -->

## Bảng đối chiếu

Failed nghĩa là kết quả khác nhãn ở ít nhất một seed, không phải lỗi phần mềm.

<!-- generated:tally -->
27 kịch bản Passed, 9 kịch bản Failed trên tổng số 36.
<!-- /generated -->

Evidence là khóa trong [comparison.json](../evaluation/results/comparison.json).

<!-- generated:scenarios -->
| Mã | Dữ liệu đầu vào | Ground Truth | Kỳ vọng | Thực tế (phương án C) | Evidence | Kết quả | Nguồn |
| --- | --- | --- | --- | --- | --- | --- | --- |
| N01 | Công việc chạy đúng lịch | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N01` | Passed | Synthetic |
| N02 | Khối lượng tăng 30% | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N02` | Passed | Synthetic |
| N03 | Công cụ lên bản vá nhỏ | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N03` | Passed | Synthetic |
| N04 | IP khác trong cùng mạng | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N04` | Passed | Synthetic |
| N05 | Lịch chạy lùi một giờ | Normal activity | Không gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.N05` | Failed | Synthetic |
| N06 | Công cụ lên phiên bản chính mới | Normal activity | Không gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.N06` | Failed | Synthetic |
| N07 | Đổi NAT, hồ sơ chưa cập nhật mạng | Normal activity | Không gắn cờ | Gắn cờ 10/10: context_mismatch 10 | `by_scenario.N07` | Failed | Synthetic |
| N08 | Chạy bù, khối lượng gấp bốn | Normal activity | Không gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.N08` | Failed | Synthetic |
| N09 | Nhiệm vụ mới, hồ sơ đã cập nhật | Normal activity | Không gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.N09` | Failed | Synthetic |
| N10 | Nhiệm vụ mới, hồ sơ chưa cập nhật | Normal activity | Không gắn cờ | Gắn cờ 10/10: business_scope_violation 10 | `by_scenario.N10` | Failed | Synthetic |
| N11 | Vài lượt đọc thủ công ngoài giờ | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N11` | Passed | Synthetic |
| N12 | Ứng dụng cấu hình sai, bị từ chối | Normal activity | Không gắn cờ | Gắn cờ 10/10: attempted_scope_violation 10 | `by_scenario.N12` | Failed | Synthetic |
| N13 | Đổi policy rồi chạy công việc như cũ | Normal activity | Không gắn cờ | Gắn cờ 0/10 | `by_scenario.N13` | Passed | Synthetic |
| V01 | Đọc một object ngoài phạm vi | Business violation | Gắn cờ | Gắn cờ 10/10: business_scope_violation 10 | `by_scenario.V01` | Passed | Synthetic |
| V02 | Xóa object trong thư mục làm việc | Business violation | Gắn cờ | Gắn cờ 10/10: business_scope_violation 10 | `by_scenario.V02` | Passed | Synthetic |
| V03 | Ghi ra thư mục ngoài phạm vi | Business violation | Gắn cờ | Gắn cờ 10/10: business_scope_violation 10 | `by_scenario.V03` | Passed | Synthetic |
| V04 | Đọc ngoài phạm vi, rải mỗi giờ một lần | Business violation | Gắn cờ | Gắn cờ 10/10: business_scope_violation 10 | `by_scenario.V04` | Passed | Synthetic |
| V05 | Đọc ngoài phạm vi từ mạng và công cụ lạ | Business violation | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10, suspected_nhi_abuse 10 | `by_scenario.V05` | Passed | Synthetic |
| V06 | Mở rộng policy rồi đọc ngoài phạm vi | Business violation | Gắn cờ | Gắn cờ 10/10: suspected_nhi_abuse 10 | `by_scenario.V06` | Passed | Synthetic |
| B01 | Đọc dồn dập dữ liệu trong phạm vi | Behavioral anomaly | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.B01` | Passed | Synthetic |
| B02 | Đọc hàng loạt vào giờ luôn trống | Behavioral anomaly | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.B02` | Passed | Synthetic |
| B03 | Dò các thư mục cũ trong phạm vi | Behavioral anomaly | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 10 | `by_scenario.B03` | Passed | Synthetic |
| B04 | Đọc thêm rất chậm trong phạm vi | Behavioral anomaly | Gắn cờ | Gắn cờ 0/10 | `by_scenario.B04` | Failed | Synthetic |
| X01 | Cùng việc, từ mạng và công cụ khác | Context mismatch | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 7, context_mismatch 3, suspected_nhi_abuse 7 | `by_scenario.X01` | Passed | Synthetic |
| X02 | Cùng việc, từ mạng khác, cùng công cụ | Context mismatch | Gắn cờ | Gắn cờ 10/10: behavioral_anomaly 6, context_mismatch 10 | `by_scenario.X02` | Passed | Synthetic |
| X03 | Credential cấp cho instance ngoài hồ sơ | Context mismatch | Gắn cờ | Gắn cờ 10/10: context_mismatch 10 | `by_scenario.X03` | Passed | Synthetic |
| X04 | Bắt chước hoàn toàn hoạt động hợp lệ | Context mismatch | Gắn cờ | Gắn cờ 0/10 | `by_scenario.X04` | Failed | Synthetic |
| I01 | Không có hồ sơ và baseline, có lệnh xóa | Insufficient evidence | Không kết luận, ghi nhận thiếu căn cứ | Gắn cờ 0/10. Ghi nhận thiếu căn cứ 10/10 | `by_scenario.I01` | Passed | Synthetic |
| I02 | Hồ sơ còn là bản nháp | Insufficient evidence | Không kết luận, ghi nhận thiếu căn cứ | Gắn cờ 0/10. Ghi nhận thiếu căn cứ 10/10 | `by_scenario.I02` | Passed | Synthetic |
| I03 | Thông tin danh tính mâu thuẫn | Insufficient evidence | Không kết luận, ghi nhận thiếu căn cứ | Gắn cờ 0/10. Ghi nhận thiếu căn cứ 10/10 | `by_scenario.I03` | Passed | Synthetic |
| I04 | Có hồ sơ, chưa có baseline, đọc dồn dập | Insufficient evidence | Không kết luận, ghi nhận thiếu căn cứ | Gắn cờ 0/10. Ghi nhận thiếu căn cứ 10/10 | `by_scenario.I04` | Passed | Synthetic |
| C01 | Policy cho phép mọi action trên mọi bucket | Configuration exposure | Báo quyền dư thừa | Báo 10/10 | `by_scenario.C01` | Passed | Synthetic |
| C02 | Policy có thêm một prefix ngoài phạm vi | Configuration exposure | Báo quyền dư thừa | Báo 10/10 | `by_scenario.C02` | Passed | Synthetic |
| C03 | Policy khớp đúng hồ sơ | Normal activity | Không báo quyền dư thừa | Báo 0/10 | `by_scenario.C03` | Passed | Synthetic |
| C04 | Policy rộng nhưng bị Deny thu hẹp đúng phạm vi | Normal activity | Không báo quyền dư thừa | Báo 0/10 | `by_scenario.C04` | Passed | Synthetic |
| C05 | Policy rộng nhưng boundary giới hạn đúng phạm vi | Normal activity | Không báo quyền dư thừa | Báo 0/10 | `by_scenario.C05` | Passed | Synthetic |
<!-- /generated -->

## Configuration exposure và Insufficient evidence

- **Cấu hình.** 5 kịch bản, 50 lượt: báo đúng 20 trường hợp dư thừa, không báo nhầm 30 trường hợp còn lại, gồm cả policy rộng đã bị Deny hoặc boundary thu hẹp.
- **Thiếu căn cứ.** 4 kịch bản, 40 lượt: sản phẩm ghi nhận thiếu dữ liệu ở cả 40 và không đưa ra kết luận nào về hoạt động.

Các con số tuyệt đối này chỉ cho thấy phần mềm làm đúng logic đã mô tả trên kịch bản do nhóm tự viết.

## Vì sao không được khái quát

- **Cùng một nhóm** viết engine, kịch bản và nhãn. Người viết đã biết cách engine hoạt động.
- **Mẫu thật sự là 27 kịch bản, không phải 270.** Trong một kịch bản, các seed gần như luôn cho cùng kết quả, nên không tính khoảng tin cậy trên 270 lượt.
- **Tỷ lệ đáng ngờ 52% là do thiết kế.** Trong thực tế tỷ lệ này thấp hơn rất nhiều, nên precision thực tế sẽ thấp hơn.
- **Log tự sinh** không có nhiễu, thiếu trường hay trễ như CloudTrail thật.
- Mỗi role chỉ có một công việc hằng ngày đều đặn.
