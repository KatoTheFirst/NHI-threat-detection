# Hướng dẫn kết nối AWS (AWS Live Mode)

Chỉ dùng account sandbox được chủ dự án cho phép. Các bước tạo trail và bucket **phát sinh chi phí**, cần chủ dự án duyệt trước. Người vận hành lab tạo tài nguyên bằng quyền riêng. Bộ thu thập chỉ có quyền đọc.

Quy trình này viết theo tài liệu AWS. Trên sandbox mới chạy thử bước 3 và lệnh inventory thủ công. Bước 1, bước 2, cloudtrail-s3 và lịch tự động với AWS thật chưa được chạy.

Thay các giá trị trong ngoặc nhọn. Không ghi giá trị thật vào Git.

Để kiểm chứng sản phẩm, dùng [lab thực nghiệm](LAB.md): script tạo sẵn trail, bucket và role chỉ đọc. Các bước dưới đây dành cho trường hợp tự cấu hình.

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
| CLOUDTRAIL_SINCE | Ngày đầu tiên cần đọc, YYYY-MM-DD. Bắt buộc khi có bucket |
| AWS_DATASET | Dataset nhận dữ liệu, mặc định `sandbox` |

4. Giữ `APP_MODE=live`. Demo Mode không gọi AWS.
5. Kiểm tra cấu hình, lệnh này không gọi AWS: `docker compose run --build --rm collector check-config`.

## 4. Thu thập

### Theo lịch

```sh
docker compose --profile aws up --build -d --wait
```

Dịch vụ `aws-worker` chụp IAM và EC2 mỗi 6 giờ, đọc log mới trong bucket mỗi 15 phút. Đổi bằng `INVENTORY_INTERVAL_SECONDS` và `COLLECT_INTERVAL_SECONDS`. Lịch lưu trong database, nên khởi động lại không gọi AWS sớm hơn. Khi AWS lỗi, dịch vụ thử lại sau 1, 2, 4 phút rồi thưa dần, và mỗi lần lỗi hiện trên dashboard kèm mã lỗi.

Để dừng gọi AWS: chọn "Ngoại tuyến" ở trang Cài đặt, hoặc chạy `docker compose stop aws-worker`.

### Thủ công

```sh
docker compose run --build --rm collector-aws inventory --dataset sandbox
docker compose run --rm collector-aws cloudtrail-s3 --dataset sandbox --since <YYYY-MM-DD>
```

### Cần biết

- Mỗi lần đọc S3 tiếp tục từ checkpoint và lùi hai ngày để nhận tệp đến muộn. Tệp đã xử lý không đọc lại.
- Chỉ `aws-worker` và `collector-aws` thấy thư mục AWS. Backend, dashboard và dịch vụ phân tích không có credential.
- Dataset luôn là `unknown`. Dữ liệu chỉ được gọi là AWS-Verified sau khi đối chiếu với bản ghi sandbox và lưu tham chiếu kiểm chứng.
- Container đọc thư mục `~/.aws` qua mount chỉ đọc nên không ghi được token mới. Khi phiên đăng nhập hết hạn, đăng nhập lại trên máy rồi chạy lại. Trên Linux, tài khoản `app` trong container cần quyền đọc thư mục đó.

## 5. Xử lý lỗi

| error_code hoặc thông báo | Cách xử lý |
| --- | --- |
| configuration_error | Thiếu biến ở bước 3, sai account hoặc đang dùng root |
| AccessDenied, UnauthorizedOperation | Thiếu quyền ở bước 2. Với S3, kiểm tra prefix và khóa KMS |
| ExpiredToken, UnauthorizedSSOTokenError và các lỗi đăng nhập khác | Đăng nhập lại trên máy. `aws-worker` tự thử lại, không cần khởi động lại |
| ProfileNotFound, NoCredentialsError | Sai `AWS_PROFILE`, hoặc `AWS_CONFIG_DIR` không trỏ tới thư mục chứa profile |
| Không có sự kiện mới | Kiểm tra prefix, Region và selector. Không suy ra là không có hoạt động |
| inserted_by_category không có Data | Data events có thể chưa bật hoặc chưa có thao tác nào |

Các số trong ngoặc vuông trỏ tới [tài liệu tham khảo](REFERENCES.md).
