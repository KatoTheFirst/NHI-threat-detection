"""Ánh xạ sự kiện CloudTrail sang IAM action và tài nguyên.

eventName là tên API, không phải IAM action: HeadObject cần s3:GetObject, ListObjectsV2 cần
s3:ListBucket, còn versionId đổi s3:GetObject thành s3:GetObjectVersion. Chỉ các API trong bảng
dưới được ánh xạ. API khác trả None để nơi gọi ghi unsupported.
Chỉ ghi action chính, không gồm action phụ thuộc tham số như s3:PutObjectTagging.
Nguồn: tài liệu tham khảo số 7, 10 và 11 trong docs/REFERENCES.md.
"""

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

S3_OBJECT_ACTIONS = {
    "GetObject": "s3:GetObject",
    "HeadObject": "s3:GetObject",
    "PutObject": "s3:PutObject",
    "CopyObject": "s3:PutObject",
    "CreateMultipartUpload": "s3:PutObject",
    "UploadPart": "s3:PutObject",
    "CompleteMultipartUpload": "s3:PutObject",
    "DeleteObject": "s3:DeleteObject",
    "DeleteObjects": "s3:DeleteObject",
}
S3_BUCKET_ACTIONS = {"ListObjects": "s3:ListBucket", "ListObjectsV2": "s3:ListBucket"}
VERSIONED = {"s3:GetObject": "s3:GetObjectVersion", "s3:DeleteObject": "s3:DeleteObjectVersion"}

# Các thao tác đổi quyền hoặc liên kết. Với những API này, IAM action trùng tên API.
IAM_ROLE_CHANGES = frozenset(
    {
        "AttachRolePolicy",
        "CreateRole",
        "DeleteRole",
        "DeleteRolePermissionsBoundary",
        "DeleteRolePolicy",
        "DetachRolePolicy",
        "PutRolePermissionsBoundary",
        "PutRolePolicy",
        "UpdateAssumeRolePolicy",
    }
)
IAM_POLICY_CHANGES = frozenset(
    {"CreatePolicyVersion", "DeletePolicyVersion", "SetDefaultPolicyVersion"}
)
IAM_PROFILE_CHANGES = frozenset({"AddRoleToInstanceProfile", "RemoveRoleFromInstanceProfile"})
EC2_PROFILE_CHANGES = frozenset(
    {
        "AssociateIamInstanceProfile",
        "DisassociateIamInstanceProfile",
        "ReplaceIamInstanceProfileAssociation",
    }
)


@dataclass
class ActionMapping:
    iam_actions: list[dict[str, str | None]]
    resource_type: str
    resource_name: str | None = None
    resource_arn: str | None = None
    bucket: str | None = None
    object_key: str | None = None
    unknown: dict[str, str] = field(default_factory=dict)


def as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def as_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def map_action(event: dict[str, Any], partition: str | None) -> ActionMapping | None:
    source, name = event.get("eventSource"), event.get("eventName")
    if not isinstance(source, str) or not isinstance(name, str):
        return None
    params = as_dict(event.get("requestParameters"))
    if source == "s3.amazonaws.com" and name in {**S3_OBJECT_ACTIONS, **S3_BUCKET_ACTIONS}:
        return _map_s3(event, name, params, partition)
    if source == "iam.amazonaws.com":
        return _map_iam(event, name, params)
    if source == "ec2.amazonaws.com" and name in EC2_PROFILE_CHANGES:
        # Vị trí instance ID trong requestParameters chưa đối chiếu được, nên để Unknown.
        reason = {"resource_name": "format_not_verified", "resource_arn": "format_not_verified"}
        return ActionMapping([_action(f"ec2:{name}", None)], "ec2_instance", unknown=reason)
    if source == "sts.amazonaws.com" and name == "AssumeRole":
        arn = as_text(params.get("roleArn"))
        mapping = ActionMapping([_action("sts:AssumeRole", arn)], "iam_role", resource_arn=arn)
        if arn:
            mapping.resource_name = arn.rsplit("/", 1)[-1]
        return mapping
    return None


def _action(action: str, resource_arn: str | None) -> dict[str, str | None]:
    return {"action": action, "resource_arn": resource_arn}


def _bucket(event: dict, params: dict) -> tuple[str | None, str]:
    """Ưu tiên ARN trong resources vì bucketName có thể là alias của access point."""
    resources = event.get("resources")
    buckets = {
        as_text(as_dict(item).get("ARN"))
        for item in (resources if isinstance(resources, list) else [])
        if as_dict(item).get("type") == "AWS::S3::Bucket"
    } - {None}
    if len(buckets) == 1:
        return buckets.pop().split(":::")[-1], ""
    if len(buckets) > 1:
        return None, "ambiguous"
    name = as_text(params.get("bucketName"))
    if name is None:
        return None, "missing"
    if name.startswith("arn:") or name.endswith("-s3alias"):
        return None, "access_point_not_resolved"
    return name, ""


def _map_s3(event: dict, name: str, params: dict, partition: str | None) -> ActionMapping:
    unknown = {}
    bucket, reason = _bucket(event, params)
    if bucket is None:
        unknown["bucket"] = reason

    def arn(path: str | None) -> str | None:
        return f"arn:{partition}:s3:::{path}" if partition and path else None

    if name in S3_BUCKET_ACTIONS:
        action, kind, key, path = S3_BUCKET_ACTIONS[name], "s3_bucket", None, bucket
        unknown["object_key"] = "not_applicable"
    else:
        action, kind = S3_OBJECT_ACTIONS[name], "s3_object"
        key = as_text(params.get("key"))
        path = f"{bucket}/{key}" if bucket and key else None
        if key is None:
            unknown["object_key"] = "missing"
        if as_text(params.get("versionId")):
            action = VERSIONED.get(action, action)
    resource_arn = arn(path)
    if resource_arn is None:
        unknown["resource_arn"] = "partition_unknown" if path else "incomplete_resource"
    if path is None:
        unknown["resource_name"] = "incomplete_resource"

    actions = [_action(action, resource_arn)]
    if name == "CopyObject":
        actions.append(_copy_source(params, arn))
    return ActionMapping(actions, kind, path, resource_arn, bucket, key, unknown)


def _copy_source(params: dict, arn) -> dict[str, str | None]:
    source = as_text(params.get("x-amz-copy-source")) or ""
    path, _, query = source.partition("?")
    path = unquote(path).lstrip("/")
    known = "/" in path and not path.startswith("arn:")
    versioned = query.startswith("versionId=")
    return _action(
        "s3:GetObjectVersion" if versioned else "s3:GetObject", arn(path) if known else None
    )


def _map_iam(event: dict, name: str, params: dict) -> ActionMapping | None:
    unknown = {}
    arn = None
    if name in IAM_ROLE_CHANGES:
        kind, resource = "iam_role", as_text(params.get("roleName"))
        if name == "CreateRole":
            role = as_dict(as_dict(event.get("responseElements")).get("role"))
            arn = as_text(role.get("arn"))
        # Chỉ có tên role, thiếu path nên không dựng ARN.
        if arn is None:
            unknown["resource_arn"] = "path_not_in_event"
    elif name in IAM_POLICY_CHANGES:
        kind, arn = "iam_policy", as_text(params.get("policyArn"))
        resource = arn.rsplit("/", 1)[-1] if arn else None
    elif name in IAM_PROFILE_CHANGES:
        kind, resource = "iam_instance_profile", as_text(params.get("instanceProfileName"))
        unknown["resource_arn"] = "path_not_in_event"
    else:
        return None
    return ActionMapping([_action(f"iam:{name}", arn)], kind, resource, arn, unknown=unknown)
