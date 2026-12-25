# Lab thực nghiệm AWS

**Trạng thái: chưa tạo tài nguyên nào, chưa chạy ca nào.** Script, template và cách chấm đã được kiểm thử ngoại tuyến. Việc tạo tài nguyên chờ chủ dự án duyệt chi phí.

## Kết quả

| Ca | Tên | Kết quả |
| --- | --- | --- |
| TC01 | Hoạt động bình thường | NOT_RUN |
| TC02 | Quyền dư thừa | NOT_RUN |
| TC03 | Sử dụng quyền ngoài nghiệp vụ | NOT_RUN |
| TC04 | Thay đổi ngữ cảnh | NOT_RUN |
| TC05 | Hành vi tăng đột biến | NOT_RUN |
| TC06 | Kết hợp nhiều tín hiệu | NOT_RUN |
| TC07 | Negative control | NOT_RUN |
| TC08 | Thiếu dữ liệu | NOT_RUN |

Bảng này chỉ được cập nhật từ `summary.md` do lệnh `evidence` sinh ra sau khi chạy thật.

## Thiết kế

```mermaid
flowchart LR
  subgraph AWS sandbox
    P[EC2 chính: sao lưu mỗi giờ] -->|S3 gateway endpoint| D[(bucket data)]
    Q[EC2 phụ: cùng role] -->|internet| D
    P & Q -.->|quyền dư thừa| R[(bucket restricted)]
    D & R --> T[CloudTrail] --> L[(bucket trail)]
  end
  L -->|role monitor, chỉ đọc| W[aws-worker] --> E[Detection Engine] --> B[Dashboard]
```

| Tài nguyên | Mục đích |
| --- | --- |
| CloudFormation stack | Gói mọi tài nguyên để tạo và xóa cùng nhau |
| Bucket data | Dữ liệu nghiệp vụ giả lập (`business/`), bản sao lưu (`backups/`), báo cáo (`reports/`) |
| Bucket restricted | Dữ liệu ngoài nhiệm vụ của workload |
| Bucket trail và CloudTrail trail nhiều Region | Ghi management write events và S3 data events của hai bucket trên |
| VPC, hai subnet, security group không có cổng vào | Mạng riêng của lab |
| S3 gateway endpoint | Cho EC2 chính một ngữ cảnh mạng khác EC2 phụ |
| IAM role backup, instance profile | Danh tính của workload. Có một inline policy đúng việc và một policy dư thừa cố ý |
| IAM role monitor | Quyền chỉ đọc của sản phẩm, đúng policy trong [kết nối AWS](AWS_SETUP.md) |
| Hai EC2 t4g.micro | Máy chính sao lưu mỗi giờ. Máy phụ chỉ bật khi chạy TC04 và TC06 |

Lệnh trên EC2 chạy qua Systems Manager, không mở SSH. Không ca nào đọc hay sao chép credential của EC2: TC04 và TC06 chạy trên một máy khác được gắn cùng role. Mọi dữ liệu do script sinh từ số thứ tự.

## Chi phí

Region ap-southeast-1, USD, chưa gồm thuế, không trừ free tier. Giá lấy từ [AWS Price List](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html) công khai, bản hiệu lực 2026-11-01 (CloudTrail) và 2026-12-01 (dịch vụ khác).

| Khoản | Đơn giá | 7 ngày |
| --- | --- | --- |
| EC2 chính | 0,0106/giờ và IPv4 công khai 0,005/giờ | 2,62 |
| EC2 phụ, khoảng 12 giờ bật | Như trên | 0,19 |
| EBS gp3, 2 ổ 8 GB | 0,096/GB-tháng | 0,36 |
| CloudTrail data events, khoảng 3000 | 0,10/100.000 | dưới 0,01 |
| CloudTrail management events | Bản đầu tiên miễn phí. Nếu account đã có trail khác: 2,00/100.000 | tối đa 0,07 |
| S3 | 0,005/1000 ghi và liệt kê, 0,004/10.000 đọc | 0,09 |
| VPC, gateway endpoint, IAM, SSM Run Command, CloudFormation | Không tính phí | 0 |
| **Tổng** | | **khoảng 3,3** |

Phương án 5 ngày khoảng 2,4. `lab plan --days N` tính lại cho số ngày khác. Chi phí thật xem ở Billing, có thể khác ước tính.

**Chốt phí.** Quá hạn đã đặt, EC2 chính tự terminate. EC2 phụ đang tắt thì không tự xóa được, nên nếu quên dọn vẫn còn phí ổ đĩa khoảng 0,77 mỗi tháng cùng phí S3 rất nhỏ. Vì vậy luôn chạy `destroy`.

## Lịch chạy

Baseline cần 5 ngày UTC trọn vẹn, và role phải tồn tại hơn 24 giờ trước các ca vi phạm, vì engine coi thay đổi quyền gần đây là một dấu hiệu tương quan.

| Ngày | Việc |
| --- | --- |
| 0 | Tạo lab, khởi động sản phẩm. Chấm TC08, duyệt hồ sơ, chấm TC02, chạy TC01 |
| 2 | TC03 trên máy chính, TC04 trên máy phụ |
| 3 | Duyệt hồ sơ phiên bản 2, chạy TC07. Chạy TC06 trên máy phụ |
| 1 đến 5 | Máy chính tự sao lưu mỗi giờ |
| 6 | Dựng baseline cho ngày 1 đến hết ngày 5, chạy TC05. Lưu bằng chứng, chụp ảnh, dọn lab |

TC03 và TC05 phải khác ngày, TC04 và TC06 phải khác ngày. Nếu cùng ngày và cùng máy, chúng nằm chung một phiên và làm thay đổi phân loại của nhau.

Phương án 5 ngày: ở trang Cài đặt đặt "Số ngày hoạt động tối thiểu" và "Số mẫu tối thiểu mỗi khung giờ" bằng 3, dựng baseline cho ngày 1 đến hết ngày 3, chạy TC05 vào ngày 4. Baseline yếu hơn và phải ghi rõ trong báo cáo.

## Cách chạy

Mọi lệnh có dạng `docker compose -f compose.yaml -f lab/compose.yaml run --build --rm lab <LỆNH>`. Dưới đây viết tắt là `lab`.

1. **Chuẩn bị.** Đặt `LAB_AWS_PROFILE` trong `.env` là profile của người vận hành. Đăng nhập, rồi chạy `lab plan` và `lab preflight`. Hai lệnh này không tạo gì.
2. **Tạo lab, có phí.** `lab create --days 7 --approve-cost`.
3. **Cho sản phẩm quyền chỉ đọc.** Thêm nội dung `private/lab/aws-profile.txt` vào `~/.aws/config`.
4. **Khởi động sản phẩm với cấu hình lab:**

   ```sh
   docker compose --env-file .env --env-file private/lab/product.env --profile aws up --build -d --wait
   ```

   Dùng đúng lệnh này mỗi lần khởi động lại trong thời gian chạy lab.
5. **Chuẩn bị hồ sơ và chạy ca:**

   | Lệnh | Ghi chú |
   | --- | --- |
   | `lab evaluate TC08` | Trước khi có hồ sơ |
   | `lab profile` | Tạo bản nháp. Xem và duyệt trên dashboard |
   | `lab evaluate TC02` | Trước TC03 |
   | `lab run TC01`, `lab evaluate TC01` | Tương tự cho TC03 đến TC06 theo lịch |
   | `lab profile --with-reports` | Phiên bản 2 cho TC07, duyệt trên dashboard rồi chạy TC07 |
   | `lab baseline <NGÀY 1> <NGÀY 6> --coverage-confirmed` | Chỉ xác nhận khi aws-worker không báo lỗi thu thập. Duyệt trên dashboard |
   | `lab status` | Xem ca nào đã chạy và đã chấm |

   `run` chỉ phát sinh hoạt động. `evaluate` chờ CloudTrail giao đủ sự kiện, thường 5 đến 15 phút, rồi mới chấm.
6. **Lưu bằng chứng.** `lab evidence`.
7. **Dọn dẹp.** `lab destroy --confirm <LAB_ID>`, rồi xóa profile `nhi-lab-monitor` khỏi `~/.aws/config`.

Phiên `aws login` hết hạn thì aws-worker báo lỗi và tự thử lại. Đăng nhập lại là đủ, log trong thời gian đó vẫn nằm trong S3 và được đọc bù.

## Cách chấm

Kỳ vọng nằm trong [cases.py](../lab/cases.py), viết trước khi chạy. Mỗi ca gắn nhãn vào user agent bằng `AWS_SDK_UA_APP_ID`, và chỉ sự kiện mang nhãn đó được dùng để chấm.

| Kết quả | Ý nghĩa |
| --- | --- |
| NOT_RUN | Chưa chấm. Đã chạy lệnh nhưng chưa `evaluate` cũng là NOT_RUN |
| PASSED, FAILED | Đủ sự kiện, quan sát khớp hoặc không khớp kỳ vọng |
| UNKNOWN_RECORDED | TC04: CloudTrail thiếu căn cứ và sản phẩm ghi nhận Unknown thay vì kết luận |
| INCONCLUSIVE | Chưa đủ dữ liệu để chấm, ví dụ thiếu sự kiện hoặc thao tác không thành công |

| Ca | Điều kiện đạt |
| --- | --- |
| TC01 | Không có cảnh báo vi phạm phạm vi |
| TC02 | Có configuration_exposure, bucket restricted chưa từng được đọc |
| TC03 | Có business_scope_violation. suspected_nhi_abuse là FAILED vì vượt quá căn cứ |
| TC04 | Có context_mismatch, hoặc UNKNOWN_RECORDED |
| TC05 | Có behavioral_anomaly kèm UnusualRequestFrequency |
| TC06 | Có suspected_nhi_abuse |
| TC07 | Không có vi phạm, sai ngữ cảnh hay nghi ngờ lạm dụng. behavioral_anomaly được chấp nhận |
| TC08 | Role chỉ có insufficient_evidence |

Script từ chối chấm nếu dataset không đến từ AWS.

## Bằng chứng

`private/lab/evidence/<LAB_ID>/` chứa dữ liệu gốc và **không đưa lên Git**:

- `stack.json`, `trail_selectors.json`, `settings.json`: cấu hình thực tế.
- `iam_policies.json`, `business_profiles.json`, `baselines.json`, `behavior.json`.
- Mỗi ca một thư mục: lệnh đã chạy và kỳ vọng (`run.json`), sự kiện CloudTrail (`cloudtrail_events.json`), cảnh báo kèm điều kiện phát hiện (`alerts.json`), kết quả (`result.json`).

`private/lab/summary.md` là bảng kết quả đã che account, ID và IP, dùng để cập nhật tài liệu này.

### Ảnh cần chụp

Script không chụp AWS Console. Che account ID, ARN và IP trước khi đưa vào báo cáo.

| Ảnh | Mở ở đâu | Cần thấy |
| --- | --- | --- |
| 1 | CloudFormation, stack `nhi-lab-<id>`, tab Resources | Tài nguyên của lab |
| 2 | IAM, role `nhi-lab-<id>-backup`, tab Permissions | Hai inline policy backup-job và deliberate-excess |
| 3 | IAM, role `nhi-lab-<id>-monitor` | Policy chỉ đọc |
| 4 | CloudTrail, trail `nhi-lab-<id>` | Data events của hai bucket, trạng thái Logging |
| 5 | EC2, hai instance | Cùng IAM role, khác subnet |
| 6 | S3, bucket trail | Tệp log trong AWSLogs |
| 7 | Dashboard, Tổng quan với dataset `lab-<id>` | Nhãn AWS Live, trạng thái thu thập |
| 8 | Dashboard, chi tiết cảnh báo của TC02, TC03, TC04, TC05, TC06 | Lý do, thực tế so với kỳ vọng, giới hạn |
| 9 | Dashboard, Hồ sơ nghiệp vụ và Hồ sơ hành vi | Expected so với declared, baseline so với hiện tại |
| 10 | CloudFormation sau khi dọn | Stack đã xóa |

## An toàn

- Chỉ chạy khi account trùng `AWS_EXPECTED_ACCOUNT_ID`, từ chối root.
- `create` cần `--approve-cost` và không ghi đè stack có sẵn. Nếu tạo hỏng, CloudFormation tự xóa phần đã tạo.
- `destroy` chỉ xóa stack và bucket mang đúng tên và đúng nhãn `nhi-lab` của lab đang mở, và cần lưu bằng chứng trước.
- Sau khi xóa, script tìm lại tài nguyên theo nhãn và báo nếu còn sót.

## Đã kiểm chứng và chưa kiểm chứng

| Hạng mục | Trạng thái |
| --- | --- |
| Account, profile, không có trail và lab khác (`preflight`) | Đã chạy trên sandbox ngày 2026-12-25, chỉ đọc |
| Template | cfn-lint đạt. Chưa tạo trên AWS |
| Script cài trên EC2, lệnh của từng ca | Đã chạy với lệnh `aws` giả. Chưa chạy trên EC2 |
| Chốt an toàn, điều kiện chấm | Kiểm thử đơn vị với phản hồi mô phỏng |
| Đọc kết quả từ API của sản phẩm | Đã chạy với dữ liệu demo Synthetic |
| Role monitor từ profile `aws login`, thu thập theo lịch, CloudTrail trên S3, mọi ca kiểm thử | **Chưa chạy** |
