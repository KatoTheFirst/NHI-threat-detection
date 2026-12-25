"""Đọc role, policy và instance profile từ IAM. Không ghi database."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote

from app.aws.access import AwsError, aws_errors
from app.db.models import PolicyType
from app.schemas import canonical_json


@dataclass(frozen=True)
class PolicyRecord:
    policy_type: PolicyType
    name: str
    document: dict[str, Any] | None  # None: AWS không trả hoặc không đọc được
    arn: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class RoleRecord:
    arn: str
    unique_id: str
    name: str
    policies: tuple[PolicyRecord, ...] = ()

    @property
    def account_id(self) -> str:
        return self.arn.split(":")[4]


@dataclass(frozen=True)
class InstanceProfileRecord:
    arn: str
    unique_id: str
    name: str
    role: RoleRecord | None  # role ở đây chỉ mang định danh, không mang policy


@dataclass
class IamSnapshot:
    observed_at: datetime
    roles: list[RoleRecord] = field(default_factory=list)
    instance_profiles: list[InstanceProfileRecord] = field(default_factory=list)


def decode_document(value: Any) -> dict[str, Any] | None:
    """IAM trả policy dạng chuỗi JSON mã hóa phần trăm. Boto3 thường đã giải mã sẵn thành dict."""
    try:
        document = json.loads(unquote(value)) if isinstance(value, str) else value
        if not isinstance(document, dict):
            return None
        canonical_json(document)
    except (ValueError, RecursionError):
        return None
    return document


class _ManagedPolicies:
    """Phiên bản có hiệu lực (default version) của managed policy, tra thêm khi trang thiếu."""

    def __init__(self, client, listed: list[dict]) -> None:
        self.client = client
        self.found: dict[str, tuple[str | None, dict | None]] = {}
        for policy in listed:
            for version in policy.get("PolicyVersionList", []):
                if version.get("IsDefaultVersion"):
                    document = decode_document(version.get("Document"))
                    if document is not None:
                        self.found[policy["Arn"]] = (version["VersionId"], document)

    def get(self, arn: str) -> tuple[str | None, dict | None]:
        if arn not in self.found:
            self.found[arn] = self._fetch(arn)
        return self.found[arn]

    def _fetch(self, arn: str) -> tuple[str | None, dict | None]:
        version = None
        try:
            with aws_errors("iam:GetPolicy"):
                version = self.client.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
            with aws_errors("iam:GetPolicyVersion"):
                response = self.client.get_policy_version(PolicyArn=arn, VersionId=version)
        except AwsError:
            return version, None
        return version, decode_document(response["PolicyVersion"].get("Document"))


def _profile_record(profile: dict) -> InstanceProfileRecord:
    roles = profile.get("Roles", [])
    role = None
    if len(roles) == 1:
        role = RoleRecord(roles[0]["Arn"], roles[0]["RoleId"], roles[0]["RoleName"])
    return InstanceProfileRecord(
        profile["Arn"], profile["InstanceProfileId"], profile["InstanceProfileName"], role
    )


def _role_policies(detail: dict, managed: _ManagedPolicies) -> list[PolicyRecord]:
    records = [
        PolicyRecord(
            PolicyType.TRUST,
            "AssumeRolePolicyDocument",
            decode_document(detail.get("AssumeRolePolicyDocument")),
        )
    ]
    for policy in detail.get("RolePolicyList", []):
        document = decode_document(policy.get("PolicyDocument"))
        records.append(PolicyRecord(PolicyType.INLINE, policy["PolicyName"], document))
    for policy in detail.get("AttachedManagedPolicies", []):
        arn = policy["PolicyArn"]
        version, document = managed.get(arn)
        records.append(
            PolicyRecord(PolicyType.MANAGED, policy["PolicyName"], document, arn, version)
        )
    if boundary := detail.get("PermissionsBoundary", {}).get("PermissionsBoundaryArn"):
        version, document = managed.get(boundary)
        name = boundary.rsplit("/", 1)[-1]
        records.append(
            PolicyRecord(PolicyType.PERMISSIONS_BOUNDARY, name, document, boundary, version)
        )
    return records


def collect_iam(client) -> IamSnapshot:
    snapshot = IamSnapshot(observed_at=datetime.now(UTC))
    details, policies = [], []
    # Đọc hết các trang trước khi ghép: policy có thể nằm ở trang khác với role dùng nó.
    with aws_errors("iam:GetAccountAuthorizationDetails"):
        paginator = client.get_paginator("get_account_authorization_details")
        for page in paginator.paginate(Filter=["Role", "LocalManagedPolicy", "AWSManagedPolicy"]):
            details.extend(page.get("RoleDetailList", []))
            policies.extend(page.get("Policies", []))

    managed = _ManagedPolicies(client, policies)
    profiles: dict[str, InstanceProfileRecord] = {}
    for detail in details:
        snapshot.roles.append(
            RoleRecord(
                detail["Arn"],
                detail["RoleId"],
                detail["RoleName"],
                tuple(_role_policies(detail, managed)),
            )
        )
        for profile in detail.get("InstanceProfileList", []):
            profiles[profile["Arn"]] = _profile_record(profile)
    snapshot.instance_profiles = list(profiles.values())
    return snapshot


def fetch_instance_profile(client, name: str) -> InstanceProfileRecord:
    """Tra profile mà EC2 nhắc tới nhưng danh sách role không có, ví dụ profile không gắn role."""
    with aws_errors("iam:GetInstanceProfile"):
        response = client.get_instance_profile(InstanceProfileName=name)
    return _profile_record(response["InstanceProfile"])
