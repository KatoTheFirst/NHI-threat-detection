# Nguồn đối chiếu

## AWS

1. [CloudTrail Data Events](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/logging-data-events-with-cloudtrail.html) — cấu hình riêng và chi phí.
2. [Event history](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/view-cloudtrail-events.html) — management events theo Region trong 90 ngày gần nhất.
3. [userIdentity](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-event-reference-user-identity.html) — định danh phiên và sessionIssuer.
4. [CloudTrail record contents](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-event-reference-record-contents.html) — trường sự kiện, thời điểm và lỗi.
5. [IAM instance profiles](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_use_switch-role-ec2_instance-profiles.html) — quan hệ profile và role.
6. [IAM evaluation logic](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html) — giới hạn khi chỉ đọc policy của role.
7. [Amazon S3 và CloudTrail](https://docs.aws.amazon.com/AmazonS3/latest/userguide/cloudtrail-logging-s3-info.html) — các API cấp object.
8. [Boto3 credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html) — chuỗi tìm thông tin xác thực.
9. [IAM identifiers](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_identifiers.html) — ARN, tên và unique ID khi tạo lại cùng tên.
10. [Quyền cần cho từng API S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-with-s3-policy-actions.html) — ánh xạ API sang IAM action, phân biệt action theo versionId.
11. Service Authorization Reference cho [IAM](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awsidentityandaccessmanagementiam.html) và [EC2](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonec2.html).
12. [GetAccountAuthorizationDetails](https://docs.aws.amazon.com/IAM/latest/APIReference/API_GetAccountAuthorizationDetails.html) — ảnh chụp role và policy, tài liệu policy mã hóa URL.
13. [DescribeInstances](https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstances.html).
14. [Tên tệp log CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-log-file-examples.html) — bố cục khóa S3, tệp giao sau có thể chứa sự kiện cũ hơn.
15. [Tạo trail bằng AWS CLI](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-create-and-update-a-trail-by-using-the-aws-cli-create-trail.html) và [bucket policy cho CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/create-s3-bucket-policy-for-cloudtrail.html).
16. [Bảng giá CloudTrail](https://aws.amazon.com/cloudtrail/pricing/).
17. [Khái niệm CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-concepts.html) — sự kiện dịch vụ toàn cầu ghi ở us-east-1.
18. Phần tử IAM policy: [Action](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_action.html), [Resource](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_resource.html), [Condition operators](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_elements_condition_operators.html).
19. [Khóa điều kiện toàn cục](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html) — aws:SourceIp không có khi yêu cầu đi qua VPC endpoint.
20. [Permissions boundary](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_boundaries.html) và [thứ tự xét Allow, Deny](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic_policy-eval-denyallow.html).
21. [IAM policy simulator](https://docs.aws.amazon.com/IAM/latest/UserGuide/access_policies_testing-policies.html) — kết quả mô phỏng có thể khác môi trường thật.

## Thống kê

22. NIST/SEMATECH e-Handbook of Statistical Methods, [Detection of Outliers](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35h.htm) — modified z-score và ngưỡng 3,5, dẫn theo Iglewicz và Hoaglin.
23. NIST/SEMATECH e-Handbook of Statistical Methods, [Measures of Scale](https://www.itl.nist.gov/div898/handbook/eda/section3/eda356.htm) — định nghĩa MAD và ảnh hưởng của phần đuôi.

## Phiên bản

- [Python](https://www.python.org/downloads/), [PostgreSQL](https://www.postgresql.org/support/versioning/), [Node.js](https://nodejs.org/en/about/previous-releases), [Docker Compose](https://github.com/docker/compose/releases/tag/v5.8.1).
- Metadata PyPI của [FastAPI](https://pypi.org/project/fastapi/0.168.4/), [Boto3](https://pypi.org/project/boto3/1.45.8/), [SQLAlchemy](https://pypi.org/project/SQLAlchemy/2.1.10/), [Alembic](https://pypi.org/project/alembic/1.20.1/), [psycopg](https://pypi.org/project/psycopg/3.3.11/) và [Pytest](https://pypi.org/project/pytest/9.2.0/).
- Metadata npm của [React](https://registry.npmjs.org/react/19.2.9), [React DOM](https://registry.npmjs.org/react-dom/19.2.9) và [TypeScript](https://registry.npmjs.org/typescript/5.9.3).

Đây là nguồn cho thiết kế và lựa chọn phiên bản. Bằng chứng thực nghiệm phải được thu riêng.
