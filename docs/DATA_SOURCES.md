# Nguồn của từng trường dữ liệu

Số trong ngoặc vuông trỏ tới [tài liệu tham khảo](REFERENCES.md). Đã đối chiếu tên trường với model API trong Boto3 1.45.8 và tài liệu AWS. Với phản hồi thật từ sandbox, mới đối chiếu được role, trust policy và managed policy. Phần còn lại mới kiểm thử bằng dữ liệu Synthetic.

## IAM

Nguồn chính là `iam:GetAccountAuthorizationDetails` [12] với bộ lọc Role, LocalManagedPolicy, AWSManagedPolicy. API này trả cả role lẫn policy trong một lượt phân trang, nên không gọi thêm `GetRole` cho từng role.

| Cột | Trường AWS |
| --- | --- |
| identities.arn, aws_unique_id, name | RoleDetailList[].Arn, RoleId, RoleName |
| identities.account_id | Phần account trong ARN |
| iam_policy_snapshots, policy_type = trust | RoleDetailList[].AssumeRolePolicyDocument |
| policy_type = inline | RoleDetailList[].RolePolicyList[].PolicyName, PolicyDocument |
| policy_type = managed | RoleDetailList[].AttachedManagedPolicies[].PolicyName, PolicyArn |
| policy_type = permissions_boundary | RoleDetailList[].PermissionsBoundary.PermissionsBoundaryArn |
| policy_version, document của managed và boundary | Policies[].PolicyVersionList[] có IsDefaultVersion. Nếu danh sách thiếu: `iam:GetPolicy` (DefaultVersionId) rồi `iam:GetPolicyVersion` (Document) |
| instance_profile_snapshots.arn, aws_unique_id, name | RoleDetailList[].InstanceProfileList[].Arn, InstanceProfileId, InstanceProfileName. Nếu EC2 nhắc tới profile không có trong danh sách: `iam:GetInstanceProfile` |
| instance_profile_snapshots.identity_id | Roles[].Arn và RoleId trong instance profile |
| observed_at | Đồng hồ máy thu thập, lúc bắt đầu gọi API |

document để trống nghĩa là policy có gắn nhưng không đọc được. Dữ liệu này không cho biết quyền hiệu lực, vì còn thiếu SCP, resource policy và session policy [6].

## EC2

Nguồn là `ec2:DescribeInstances` [13], gọi theo từng Region.

| Cột | Trường AWS |
| --- | --- |
| workloads.arn | Ghép từ partition của người gọi, Region, Reservations[].OwnerId và InstanceId |
| workload_snapshots.state, vpc_id, subnet_id | State.Name, VpcId, SubnetId |
| ip_addresses.private | PrivateIpAddress, NetworkInterfaces[].PrivateIpAddresses[].PrivateIpAddress |
| ip_addresses.public | PublicIpAddress, NetworkInterfaces[].PrivateIpAddresses[].Association.PublicIp |
| ip_addresses.ipv6 | NetworkInterfaces[].Ipv6Addresses[].Ipv6Address |
| tags | Tags[]. Giá trị của khóa giống bí mật bị che |
| instance_profile_arn, instance_profile_unique_id | IamInstanceProfile.Arn, IamInstanceProfile.Id |
| identity_id | Role trong instance profile, chỉ khi cả ARN và ID của profile khớp |

role_link nhận một trong các giá trị: observed, no_instance_profile, profile_without_role, profile_id_mismatch, profile_not_readable.

## CloudTrail

Nguồn là tệp log của trail [4], import từ máy hoặc đọc bằng `s3:ListObjectsV2` và `s3:GetObject`. Không dùng `LookupEvents` vì event history chỉ có management events [2].

### Sự kiện thô (raw_events)

| Cột | Nguồn |
| --- | --- |
| event_id, occurred_at | eventID, eventTime |
| account_id | recipientAccountId. Bản ghi thiếu trường này bị loại và được đếm |
| received_at | Đồng hồ máy thu thập |
| source, source_ref | Cách nhận, cùng tên tệp hoặc khóa S3 và vị trí bản ghi |
| payload | Toàn bộ bản ghi sau khi xóa token và băm access key. Gồm cả sessionContext, requestParameters, resources |

### Sự kiện chuẩn hóa (normalized_events, sts_sessions)

| Cột | Trường CloudTrail |
| --- | --- |
| event_source, event_name, event_category, region | eventSource, eventName, eventCategory, awsRegion |
| source_ip_address | sourceIPAddress. Có thể là tên dịch vụ AWS thay vì IP |
| user_agent, vpc_endpoint_id | userAgent, vpcEndpointId |
| user_identity_type, principal_arn | userIdentity.type, userIdentity.arn |
| identity_id | userIdentity.sessionContext.sessionIssuer.arn và principalId [3] |
| session_ref | sessionIssuer.principalId, tên phiên trong userIdentity.principalId, sessionContext.attributes.creationDate, accessKeyId đã băm |
| sts_sessions.candidate_instance_id | Tên phiên có dạng instance ID. Chỉ là ứng viên |
| workload_id | userIdentity.inScopeOf.credentialsIssuedTo khi issuerType là AWS::EC2::Instance |
| bucket | resources[] loại AWS::S3::Bucket, nếu không có thì requestParameters.bucketName |
| object_key | requestParameters.key |
| resource_arn | S3: ghép từ partition, bucket và key. IAM: policyArn hoặc responseElements.role.arn. STS: roleArn |
| iam_actions | Bảng ánh xạ bên dưới |
| error_code, outcome | errorCode, errorMessage, responseElements |

Tài liệu AWS mô tả inScopeOf bằng ví dụ Lambda. Giá trị cho EC2 cần được xác nhận trên sandbox.

outcome là denied với mã từ chối truy cập đã biết, failed với mã lỗi khác. Nó chỉ là succeeded khi API được hỗ trợ và sự kiện không có dấu hiệu lỗi, vì một số dịch vụ ghi lỗi trong responseElements [4]. Các trường hợp còn lại là unknown.

### Ánh xạ sang IAM action [7, 10, 11]

| eventName | IAM action |
| --- | --- |
| GetObject, HeadObject | s3:GetObject, hoặc s3:GetObjectVersion khi có versionId |
| PutObject, CreateMultipartUpload, UploadPart, CompleteMultipartUpload | s3:PutObject |
| CopyObject | s3:PutObject ở đích và s3:GetObject (hoặc GetObjectVersion) ở nguồn |
| DeleteObject | s3:DeleteObject, hoặc s3:DeleteObjectVersion khi có versionId |
| DeleteObjects | s3:DeleteObject. Danh sách key không có nên object_key là Unknown |
| ListObjects, ListObjectsV2 | s3:ListBucket |
| Thay đổi policy của role, policy version, boundary, instance profile | iam: cùng tên API |
| Associate, Disassociate, ReplaceIamInstanceProfileAssociation | ec2: cùng tên API. Tài nguyên là Unknown |
| AssumeRole | sts:AssumeRole |

Bảng chỉ ghi action chính, không gồm action phụ như s3:PutObjectTagging hay quyền KMS. API khác có action_status là unsupported.

### Lý do trong unknown_fields

| Giá trị | Ý nghĩa |
| --- | --- |
| missing, invalid | Sự kiện không có trường, hoặc giá trị sai kiểu hay quá dài |
| not_applicable | API này không có loại tài nguyên đó |
| unsupported_api | API chưa có ánh xạ |
| not_role_session, issuer_unknown, issuer_inconsistent | Không phải phiên role, chưa rõ role, hoặc các trường định danh mâu thuẫn |
| session_name_only, no_workload_evidence | Chỉ có tên phiên giống instance ID, hoặc không có căn cứ nào |
| path_not_in_event | Sự kiện IAM chỉ có tên, thiếu path nên không dựng ARN |
| access_point_not_resolved, ambiguous, incomplete_resource, partition_unknown | Không đủ dữ liệu để xác định bucket hoặc ARN |
| error_message_without_code, error_in_response_elements | Có dấu hiệu lỗi nhưng thiếu mã chuẩn |
| format_not_verified | Chưa đối chiếu được vị trí trường trong sự kiện thật |
