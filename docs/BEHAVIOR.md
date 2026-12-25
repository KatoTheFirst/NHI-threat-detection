# Baseline hành vi và phát hiện khác thường

Số trong ngoặc vuông trỏ tới [tài liệu tham khảo](REFERENCES.md). Mã nằm trong [behavior.py](../backend/app/analysis/behavior.py), [baselines.py](../backend/app/analysis/baselines.py) và [behavior_runner.py](../backend/app/analysis/behavior_runner.py).

Một hành vi chưa từng thấy có thể là bản cập nhật phần mềm, lịch chạy mới hoặc việc vận hành thủ công. Các tín hiệu ở đây chỉ nói "khác với lịch sử đã học", không nói "là tấn công".

## Đơn vị của baseline

Mỗi baseline thuộc một identity ARN, một workload, một giai đoạn học và một số phiên bản. Workload lấy từ căn cứ trong CloudTrail. Các sự kiện chưa rõ workload được đưa vào nhóm riêng `unresolved` và mọi tín hiệu từ nhóm này có giới hạn `workload_unresolved`, vì nhóm có thể chứa nhiều máy dùng chung role. Các role không bao giờ được gộp.

## Đặc trưng

| Đặc trưng | Cách rút gọn | Lý do |
| --- | --- | --- |
| API | eventSource và eventName | |
| Tài nguyên | Bucket và thư mục. Số thành `{n}`, UUID và chuỗi hex dài thành `{id}` | Nếu so từng key, công việc ghi thư mục theo ngày sẽ luôn là tài nguyên mới |
| Nguồn mạng | VPC endpoint nếu có, nếu không thì mạng /24 (IPv4) hoặc /48 (IPv6) | Giảm nhiễu khi IP đổi trong cùng mạng |
| Công cụ | Tên và phiên bản chính trong user agent, ví dụ `aws-cli/2` | Bản vá nhỏ không phải công cụ mới |
| Tần suất | Số yêu cầu mỗi giờ UTC theo từng API | |
| Thời gian hoạt động | Số sự kiện theo 24 giờ UTC | Đưa vào bằng chứng |
| Kết quả | Số lượng theo outcome, tỷ lệ thành công và thất bại | Chỉ mô tả, chưa sinh tín hiệu |

Rút gọn làm mất chi tiết: một nguồn khác trong cùng mạng /24, hoặc một thư mục chỉ khác phần số, sẽ không được coi là mới. Bằng chứng luôn giữ giá trị gốc.

Yêu cầu bị từ chối được đếm vào tần suất và tỷ lệ, nhưng không đưa vào các tập giá trị bình thường.

## Phát hiện tính mới

Sinh NewAPI, NewResource, NewSource, NewClient khi giá trị không có trong tập đã học. Mỗi đặc trưng cần ít nhất 30 sự kiện có giá trị trong ít nhất 5 ngày hoạt động và không quá 5000 giá trị. Không đủ thì đặc trưng đó không được so và InsufficientBaseline ghi lý do.

```text
với mỗi sự kiện e của (identity, workload):
    B ← baseline đã duyệt có hiệu lực tại e.thời_điểm
    nếu không có B:
        nếu e nằm trong hoặc trước giai đoạn học: bỏ qua
        ngược lại: ghi InsufficientBaseline
        chuyển sang sự kiện tiếp theo
    với mỗi đặc trưng f trong {API, tài nguyên, nguồn, công cụ}:
        v ← rút_gọn(e, f)
        nếu v chưa biết hoặc B[f] không đủ dữ liệu: bỏ qua f
        nếu v không thuộc B[f]: sinh tín hiệu New(f) kèm v, các giá trị đã biết và phiên bản B
```

## Phát hiện tần suất khác thường

Với số yêu cầu `x` của một API trong một giờ và lịch sử `H` của cùng khung giờ:

```text
m   = median(H)
MAD = median(|h − m|),  h ∈ H
s   = max(1.4826 × MAD, √m, 1)
z   = (x − m) / s
khác thường ⇔ z > 3.5 và x − m ≥ 5
```

**Nguồn gốc.** Khi `1.4826 × MAD` là số hạng lớn nhất, `z` trùng với modified z-score `0.6745 × (x − m) / MAD`. Ngưỡng 3,5 là khuyến nghị của Iglewicz và Hoaglin, được NIST dẫn lại [22].

**Vì sao chọn Median/MAD.** Trung vị và MAD ít bị kéo lệch bởi vài giá trị rất lớn trong giai đoạn học [23], còn trung bình và độ lệch chuẩn thì có. Công thức có thể tính tay để giải thích từng tín hiệu. Phương pháp phân vị cần nhiều mẫu hơn để ước lượng phần đuôi, trong khi mỗi khung giờ chỉ có thêm một mẫu mỗi ngày. Chưa có căn cứ cho thấy cần Machine Learning.

**Phần tự đề xuất.** Sàn `max(√m, 1)` và mức chênh tối thiểu 5 là lựa chọn thiết kế của dự án, không lấy từ NIST. √m là độ lệch chuẩn của quá trình đếm Poisson có trung bình m. Các tham số chưa được hiệu chỉnh trên dữ liệu thật.

| Tình huống | Cách xử lý |
| --- | --- |
| Quá ít dữ liệu | Khung giờ cần ít nhất 5 mẫu. Nếu không, không kết luận và ghi `too_few_slot_samples` |
| MAD bằng 0 | Dùng sàn thay cho phép chia cho 0, ghi giới hạn `zero_spread`. Ví dụ lịch sử luôn là 20 thì 35 không bị báo, 36 bị báo |
| Workload theo lịch | So với cùng giờ UTC, tách ngày thường và cuối tuần. Khối lượng lớn đúng lịch không bị báo, nhưng cùng khối lượng đó vào giờ luôn trống thì bị báo |
| Thiếu mẫu riêng cho cuối tuần | Dùng cùng giờ của mọi ngày, ghi `mixed_day_types` và hạ mức chắc chắn |
| Giờ không có log | Chỉ tính là 0 yêu cầu khi người vận hành xác nhận log đầy đủ (`coverage_confirmed`). Nếu không, giờ trống là chưa biết. Các khoảng mất log khai trong `gaps` luôn bị bỏ |
| Dữ liệu đến muộn | Sự kiện được xét theo thời điểm xảy ra. Giờ bị ảnh hưởng được tính lại, kết quả cũ được giữ dưới revision trước |

Chỉ xét phía tăng. Số yêu cầu giảm có thể do log chưa đến nên không sinh tín hiệu. Lịch hằng tuần hoặc hằng tháng vẫn có thể bị báo, vì nhóm so sánh chỉ phân biệt ngày thường với cuối tuần.

```text
với mỗi (identity, workload, API, giờ) có x yêu cầu sau giai đoạn học:
    H ← lịch sử của (loại ngày, giờ), nếu dưới 5 mẫu thì lấy (mọi ngày, giờ)
    nếu H dưới 5 mẫu: ghi InsufficientBaseline, chuyển sang giờ tiếp theo
    tính m, MAD, s, z
    nếu z > 3.5 và x − m ≥ 5: sinh UnusualRequestFrequency
```

API không có trong lịch sử thuộc về NewAPI, không xét tần suất.

## Vòng đời

1. **Chọn giai đoạn học.** Người vận hành gửi khoảng thời gian, xác nhận độ đầy đủ của log nếu có căn cứ, và khai các khoảng mất log.
2. **Dựng bản nháp.** Hệ thống phân tích toàn bộ sự kiện trước, rồi loại các sự kiện đang có tín hiệu vượt phạm vi nghiệp vụ, mạng hoặc workload ngoài hồ sơ, tính mới hay tần suất. Giờ của API có sự kiện bị loại cũng không dùng để tính tần suất. Số bị loại nằm trong `excluded`.
3. **Duyệt.** Baseline được dựng lại ngay lúc duyệt. Nếu dữ liệu đã đổi, ví dụ có sự kiện đến muộn, lệnh duyệt bị từ chối. Baseline chỉ có hiệu lực sau giai đoạn học, nên dữ liệu không bị so với chính nó.
4. **Cập nhật.** Không có cập nhật tự động. Thay đổi hợp lệ được đưa vào phiên bản mới bằng `accepted_event_ids` hoặc `accepted_rules`, bắt buộc kèm `change_reason`. Duyệt với `replace_current` để kết thúc phiên bản cũ.

Lần học đầu tiên chưa có baseline để so, nên chỉ tín hiệu của Phase 3 giúp loại sự kiện. Nếu giai đoạn đó đã có hành vi lạm dụng mà không vượt hồ sơ nghiệp vụ, nó sẽ được học như bình thường. Vì vậy cần người có thẩm quyền xem lại trước khi duyệt.

## Tín hiệu

| Tín hiệu | Đối tượng | Mức chắc chắn |
| --- | --- | --- |
| NewAPI, NewResource | Sự kiện | medium. low nếu log chưa được xác nhận đầy đủ, hoặc API từng bị từ chối trong giai đoạn học |
| NewSource, NewClient | Sự kiện | low, vì IP và user agent dễ thay đổi |
| UnusualRequestFrequency | Một API trong một giờ | medium. low nếu log chưa được xác nhận đầy đủ hoặc phải so với mọi ngày |
| InsufficientBaseline | Identity và workload | Không có |

Mỗi tín hiệu có giá trị quan sát (`observed`), giá trị lịch sử (`history`), baseline và phiên bản, lý do và giới hạn. Baseline học cách sự kiện hơn 90 ngày có thêm giới hạn `baseline_old`.

## Kiểm thử

[Fixture có nhãn](../backend/tests/fixtures/synthetic_behavior.json) mô tả một công việc chạy lúc 01:00 UTC trong ba tuần và chín ca: ba ca bình thường, sáu ca khác thường. Cả chín ca cho đúng tín hiệu kỳ vọng. Đây là dữ liệu **Synthetic** do nhóm tự viết cùng với thuật toán. Kết quả chỉ cho thấy mã làm đúng mô tả, không cho biết tỷ lệ phát hiện hay cảnh báo sai trên hệ thống thật.
