# Kết nối AWS account và bật CloudTrail

Chỉ dùng account sandbox được chủ dự án cho phép. Các bước tạo trail và bucket **phát sinh chi phí**, cần chủ dự án duyệt trước. Người vận hành lab tạo tài nguyên bằng quyền riêng. Bộ thu thập chỉ có quyền đọc.

Quy trình này viết theo tài liệu AWS. Trên sandbox mới chạy thử bước 3 và lệnh inventory ở bước 4. Bước 1, bước 2 và cloudtrail-s3 chưa được chạy.

Thay các giá trị trong ngoặc nhọn. Không ghi giá trị thật vào Git.

## 1. Bật CloudTrail

1. Tạo bucket riêng cho log, giữ Block Public Access. Gắn bucket policy cho phép CloudTrail ghi theo [mẫu của AWS](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/create-s3-bucket-policy-for-cloudtrail.html).
2. Tạo trail nhiều Region rồi bắt đầu ghi:

   ```sh
   aws cloudtrail create-trail --name <TRAIL> --s3-bucket-name <LOG_BUCKET> --is-multi-region-trail
   aws cloudtrail start-logging --name <TRAIL>
   ```

3. Bật data events cho bucket thử nghiệm. Trail không ghi data events theo mặc định [1]. Lưu nội dung sau thành `selectors.json`:

   ```json
   [
     {
       "Name": "Management events",
       "FieldSelectors": [{ "Field": "eventCategory", "Equals": ["Management"] }]
     },
     {
       "Name": "S3 object events of the lab bucket",
       "FieldSelectors": [
         { "Field": "eventCategory", "Equals": ["Data"] },
         { "Field": "resources.type", "Equals": ["AWS::S3::Object"] },
         { "Field": "resources.ARN", "StartsWith": ["arn:aws:s3:::<LAB_BUCKET>/"] }
       ]
     }
   ]
   ```

   ```sh
   aws cloudtrail put-event-selectors --trail-name <TRAIL> --advanced-event-selectors file://selectors.json
   aws cloudtrail get-event-selectors --trail-name <TRAIL>
   ```

   Lệnh này thay toàn bộ selector đang có của trail, nên phải giữ mục Management. Không chọn bucket chứa log: mỗi lần CloudTrail hoặc bộ thu thập truy cập bucket đó sẽ sinh thêm sự kiện.

**Chi phí.** Data events được tính theo số sự kiện, management events miễn phí cho bản đầu tiên, cộng phí lưu trữ và yêu cầu S3. Xem [bảng giá hiện hành](https://aws.amazon.com/cloudtrail/pricing/) trước khi bật.

**Độ trễ.** CloudTrail thường giao log sau khoảng 5 phút, không cam kết thời gian. Sự kiện trước lúc bật không được ghi.

**Dọn dẹp.** Sau thử nghiệm, xóa trail bằng `aws cloudtrail delete-trail --name <TRAIL>`. Bucket và log cần xóa riêng.

## 2. Tạo quyền chỉ đọc cho bộ thu thập

Gắn policy sau cho một role hoặc permission set riêng. Không dùng root hay quyền quản trị.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadInventory",
      "Effect": "Allow",
      "Action": [
        "iam:GetAccountAuthorizationDetails",
        "iam:GetInstanceProfile",
        "iam:GetPolicy",
        "iam:GetPolicyVersion",
        "ec2:DescribeInstances"
      ],
      "Resource": "*"
    },
    {
      "Sid": "ListTrailLogs",
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::<LOG_BUCKET>",
      "Condition": {
        "StringLike": { "s3:prefix": "<PREFIX/>AWSLogs/<ACCOUNT_ID>/CloudTrail/*" }
      }
    },
    {
      "Sid": "ReadTrailLogs",
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::<LOG_BUCKET>/<PREFIX/>AWSLogs/<ACCOUNT_ID>/CloudTrail/*"
    }
  ]
}
```

Bỏ `<PREFIX/>` nếu trail không có prefix. Với organization trail, chèn `<ORG_ID>/` trước account ID. Nếu log mã hóa bằng SSE-KMS, thêm `kms:Decrypt` trên đúng khóa đó. `GetAccountAuthorizationDetails` đọc cấu hình IAM của cả account, nên hãy coi database cục bộ là dữ liệu nhạy cảm.

## 3. Cấu hình ứng dụng

1. Tạo AWS profile trên máy bằng `aws configure sso` hoặc profile assume role. Đăng nhập bằng `aws sso login --profile <PROFILE>`. Profile tạo bằng `aws login` cũng dùng được. Không dán access key vào `.env`, mã nguồn hay hội thoại.
2. Kiểm tra đúng account: `aws sts get-caller-identity --profile <PROFILE>`.
3. Điền `.env`:

| Biến | Giá trị |
| --- | --- |
| AWS_COLLECTION_ENABLED | true |
| AWS_PROFILE | Tên profile |
| AWS_EXPECTED_ACCOUNT_ID | Account sandbox. Bộ thu thập dừng nếu credential thuộc account khác |
| AWS_REGIONS | Các Region cần đọc, cách nhau bằng dấu phẩy. Thêm us-east-1 vì sự kiện IAM được ghi ở đó [17] |
| CLOUDTRAIL_BUCKET, CLOUDTRAIL_BUCKET_REGION | Bucket log và Region của nó |
| CLOUDTRAIL_PREFIX, CLOUDTRAIL_ORGANIZATION_ID | Để trống nếu không dùng |

## 4. Thu thập

```sh
docker compose run --build --rm collector-aws inventory --dataset sandbox
docker compose run --rm collector-aws cloudtrail-s3 --dataset sandbox --since <YYYY-MM-DD>
docker compose run --rm collector status --dataset sandbox
```

- Lần đầu cần `--since`. Các lần sau tiếp tục từ checkpoint và lùi hai ngày để nhận tệp đến muộn. Đổi bằng `--lookback-days`.
- Chạy định kỳ: thêm `--every 900` để lặp mỗi 15 phút. Dừng bằng Ctrl+C.
- Dataset luôn là `unknown`. Dữ liệu chỉ được gọi là AWS-Verified sau khi đối chiếu với bản ghi sandbox và lưu tham chiếu kiểm chứng.
- Container đọc thư mục `~/.aws` qua mount chỉ đọc nên không ghi được token mới. Khi phiên đăng nhập hết hạn, đăng nhập lại trên máy rồi chạy lại. Trên Linux, tài khoản `app` trong container cần quyền đọc thư mục đó.

## 5. Xử lý lỗi

| error_code hoặc thông báo | Cách xử lý |
| --- | --- |
| configuration_error | Thiếu biến ở bước 3, sai account hoặc đang dùng root |
| AccessDenied, UnauthorizedOperation | Thiếu quyền ở bước 2. Với S3, kiểm tra prefix và khóa KMS |
| ExpiredToken, UnauthorizedSSOTokenError | Đăng nhập lại |
| Không có sự kiện mới | Kiểm tra prefix, Region và selector. Không suy ra là không có hoạt động |
| inserted_by_category không có Data | Data events có thể chưa bật hoặc chưa có thao tác nào |

Các số trong ngoặc vuông trỏ tới [tài liệu tham khảo](REFERENCES.md).
