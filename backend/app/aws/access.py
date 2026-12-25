"""Cổng vào AWS duy nhất: chỉ đọc, đúng account đã khai báo, không dùng root."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.core.errors import AppError, ConfigurationError

# Lớp bảo vệ thứ hai sau IAM policy. Client chỉ gọi được các thao tác đọc này.
ALLOWED_OPERATIONS = frozenset(
    {
        ("sts", "GetCallerIdentity"),
        ("iam", "GetAccountAuthorizationDetails"),
        ("iam", "GetInstanceProfile"),
        ("iam", "GetPolicy"),
        ("iam", "GetPolicyVersion"),
        ("ec2", "DescribeInstances"),
        ("s3", "ListObjectsV2"),
        ("s3", "GetObject"),
        ("s3", "HeadBucket"),  # Boto3 tự gọi khi bucket nằm ở Region khác
    }
)

CLIENT_CONFIG = Config(
    retries={"mode": "standard", "total_max_attempts": 5},
    connect_timeout=5,
    read_timeout=30,
)


class AwsError(AppError):
    """Lỗi AWS đã rút gọn. Không giữ thông điệp gốc vì có thể chứa ARN hoặc account."""

    status_code = 502
    code = "aws_error"

    def __init__(self, operation: str, reason: str) -> None:
        self.reason = reason
        super().__init__(f"{operation} failed: {reason}")


class OperationNotAllowedError(RuntimeError):
    pass


@contextmanager
def aws_errors(operation: str) -> Iterator[None]:
    try:
        yield
    except ClientError as error:
        reason = str(error.response.get("Error", {}).get("Code", "ClientError"))
    except BotoCoreError as error:
        reason = type(error).__name__
    else:
        return
    raise AwsError(operation, reason) from None


def _allow_only_reads(model: Any, **_: Any) -> None:
    operation = (model.service_model.service_name, model.name)
    if operation not in ALLOWED_OPERATIONS:
        raise OperationNotAllowedError(f"{operation[0]}:{operation[1]} is not an allowed read")


def read_only_client(session: boto3.Session, service: str, region: str | None = None, **kwargs):
    """Gắn bộ lọc trên từng client, không trên session, để provider chain vẫn assume role được."""
    client = session.client(service, region_name=region, config=CLIENT_CONFIG, **kwargs)
    client.meta.events.register_first("provide-client-params", _allow_only_reads)
    return client


@dataclass(frozen=True)
class AwsAccess:
    session: boto3.Session
    account_id: str
    partition: str

    def client(self, service: str, region: str | None = None):
        return read_only_client(self.session, service, region)


def verify_caller(sts_client, expected_account_id: str) -> tuple[str, str]:
    """Trả (account_id, partition) nếu người gọi không phải root và đúng account đã khai báo."""
    with aws_errors("sts:GetCallerIdentity"):
        caller = sts_client.get_caller_identity()
    if caller["Arn"].endswith(":root"):
        raise ConfigurationError("Root credentials are not allowed")
    if caller["Account"] != expected_account_id:
        raise ConfigurationError("Credentials do not belong to AWS_EXPECTED_ACCOUNT_ID")
    return caller["Account"], caller["Arn"].split(":")[1]


def open_access(settings: Settings) -> AwsAccess:
    if not settings.aws_collection_enabled:
        raise ConfigurationError("AWS collection is disabled. Set AWS_COLLECTION_ENABLED=true")
    if not settings.aws_expected_account_id or not settings.region_list:
        raise ConfigurationError("AWS_EXPECTED_ACCOUNT_ID and AWS_REGIONS are required")
    region = settings.region_list[0]
    with aws_errors("credentials"):
        session = boto3.Session(profile_name=settings.aws_profile, region_name=region)
    account_id, partition = verify_caller(
        read_only_client(session, "sts", region), settings.aws_expected_account_id
    )
    return AwsAccess(session, account_id, partition)
