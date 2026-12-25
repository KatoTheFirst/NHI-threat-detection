"""Đổi một sự kiện CloudTrail đã lưu thành schema thống nhất. Hàm thuần, không truy cập database.

Trường không có trong sự kiện để None và ghi lý do vào unknown_fields.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from app.cloudtrail.actions import as_dict, as_text, map_action
from app.db.models import ActionStatus, EventOutcome
from app.schemas import IdentityInput

NORMALIZER_VERSION = "cloudtrail-1"

DENIED_CODES = frozenset(
    {
        "AccessDenied",
        "AccessDeniedException",
        "Client.UnauthorizedOperation",
        "UnauthorizedOperation",
        "VpceAccessDenied",
    }
)
_INSTANCE_ID = re.compile(r"i-[0-9a-f]{8,17}")
_INSTANCE_ARN = re.compile(r"arn:aws[a-z-]*:ec2:[a-z0-9-]+:([0-9]{12}):instance/i-[0-9a-f]{8,17}")
_SESSION_ARN = re.compile(r"arn:aws[a-z-]*:sts::([0-9]{12}):assumed-role/([^/]+)/(.+)")

# Trường lấy thẳng từ sự kiện: tên cột -> (tên trong CloudTrail, độ dài tối đa của cột)
_DIRECT_FIELDS = {
    "event_source": ("eventSource", 128),
    "event_name": ("eventName", 128),
    "event_category": ("eventCategory", 32),
    "region": ("awsRegion", 32),
    "source_ip_address": ("sourceIPAddress", 255),
    "user_agent": ("userAgent", None),
    "vpc_endpoint_id": ("vpcEndpointId", 128),
}


@dataclass(frozen=True)
class SessionEvidence:
    session_ref: str
    created_at: datetime | None
    candidate_instance_id: str | None
    issued_to_instance_arn: str | None


@dataclass(frozen=True)
class NormalizedResult:
    fields: dict[str, Any]
    issuer: IdentityInput | None  # role đã cấp phiên
    session: SessionEvidence | None


def normalize(event: dict[str, Any]) -> NormalizedResult:
    unknown: dict[str, str] = {}
    fields: dict[str, Any] = {}

    def take(column: str, value: Any, max_length: int | None) -> None:
        text = as_text(value)
        if text is None:
            unknown[column] = "missing" if value in (None, "") else "invalid"
        elif max_length and len(text) > max_length:
            text, unknown[column] = None, "invalid"
        fields[column] = text

    for column, (name, max_length) in _DIRECT_FIELDS.items():
        take(column, event.get(name), max_length)
    user = as_dict(event.get("userIdentity"))
    take("user_identity_type", user.get("type"), 64)
    take("principal_arn", user.get("arn"), 2048)

    issuer, issuer_problem = _role_issuer(user)
    if issuer is None:
        unknown["identity_id"] = issuer_problem
    session, session_problem = _session(user, issuer)
    if session is None:
        unknown["session_ref"] = session_problem
    if session is None or session.issued_to_instance_arn is None:
        candidate = session is not None and session.candidate_instance_id is not None
        unknown["workload_id"] = "session_name_only" if candidate else "no_workload_evidence"

    principal_arn = fields["principal_arn"]
    partition_source = issuer.arn if issuer else principal_arn
    parts = partition_source.split(":") if partition_source else []
    partition = parts[1] if len(parts) > 1 and parts[0] == "arn" else None
    mapping = map_action(event, partition)
    columns = ("resource_type", "resource_name", "resource_arn", "bucket", "object_key")
    if mapping:
        unknown.update(mapping.unknown)
        fields["action_status"] = ActionStatus.MAPPED
        fields["iam_actions"] = mapping.iam_actions
        for column in columns:
            max_length = {"bucket": 255}.get(column)
            value = getattr(mapping, column)
            if value is not None and max_length and len(value) > max_length:
                value, unknown[column] = None, "invalid"
            fields[column] = value
            if value is None:
                is_s3 = mapping.resource_type.startswith("s3")
                s3_only = column in ("bucket", "object_key") and not is_s3
                unknown.setdefault(column, "not_applicable" if s3_only else "missing")
    else:
        fields["action_status"] = ActionStatus.UNSUPPORTED
        fields["iam_actions"] = []
        for column in columns:
            fields[column], unknown[column] = None, "unsupported_api"

    fields["outcome"], fields["error_code"], reason = _outcome(event, supported=bool(mapping))
    if reason:
        unknown["outcome"] = unknown["error_code"] = reason
    fields["unknown_fields"] = unknown
    return NormalizedResult(fields, issuer, session)


def _outcome(event: dict, supported: bool) -> tuple[EventOutcome, str | None, str | None]:
    code = event.get("errorCode")
    if code:
        if not isinstance(code, str) or len(code) > 1024:
            return EventOutcome.UNKNOWN, None, "invalid"
        outcome = EventOutcome.DENIED if code in DENIED_CODES else EventOutcome.FAILED
        return outcome, code, None
    if event.get("errorMessage"):
        return EventOutcome.UNKNOWN, None, "error_message_without_code"
    # Một số dịch vụ ghi lỗi trong responseElements, nên thiếu errorCode không chắc là thành công.
    response = {str(key).lower() for key in as_dict(event.get("responseElements"))}
    if response & {"error", "errors", "errorcode", "errormessage"}:
        return EventOutcome.UNKNOWN, None, "error_in_response_elements"
    if not supported:
        return EventOutcome.UNKNOWN, None, "unsupported_api"
    return EventOutcome.SUCCEEDED, None, None


def _role_issuer(user: dict) -> tuple[IdentityInput | None, str]:
    """Chấp nhận sessionIssuer khi đủ định danh ổn định và không mâu thuẫn với userIdentity."""
    if user.get("type") != "AssumedRole":
        return None, "missing" if not user.get("type") else "not_role_session"
    issuer = as_dict(as_dict(user.get("sessionContext")).get("sessionIssuer"))
    if not issuer.get("arn") or not issuer.get("principalId"):
        return None, "missing"
    try:
        identity = IdentityInput(
            account_id=str(issuer["arn"]).split(":")[4],
            arn=issuer["arn"],
            aws_unique_id=issuer["principalId"],
        )
    except (ValidationError, IndexError):
        return None, "invalid"

    session_arn = _SESSION_ARN.fullmatch(str(user.get("arn") or ""))
    principal = str(user.get("principalId") or "")
    consistent = (
        issuer.get("type") in (None, "Role")
        and issuer.get("accountId") in (None, identity.account_id)
        and issuer.get("userName") in (None, identity.name)
        and (not principal or principal.split(":")[0] == identity.aws_unique_id)
        and (
            not user.get("arn")
            or (
                session_arn is not None
                and session_arn.group(1) == identity.account_id
                and session_arn.group(2) == identity.name
            )
        )
    )
    return (identity, "") if consistent else (None, "issuer_inconsistent")


def _session(user: dict, issuer: IdentityInput | None) -> tuple[SessionEvidence | None, str]:
    if issuer is None:
        return None, "issuer_unknown"
    name = str(user.get("principalId") or "").partition(":")[2]
    attributes = as_dict(as_dict(user.get("sessionContext")).get("attributes"))
    created_at = _time(attributes.get("creationDate"))
    access_key = as_text(user.get("accessKeyId"))  # đã được băm khi tiếp nhận
    if not name or (created_at is None and access_key is None):
        return None, "missing"  # không đủ để phân biệt các phiên trùng tên

    parts = [issuer.aws_unique_id, name, created_at and created_at.isoformat(), access_key]
    digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
    scope = as_dict(user.get("inScopeOf"))
    instance_arn = None
    if scope.get("issuerType") == "AWS::EC2::Instance":
        match = _INSTANCE_ARN.fullmatch(str(scope.get("credentialsIssuedTo")))
        instance_arn = match.group() if match else None
    candidate = name if _INSTANCE_ID.fullmatch(name) else None
    return SessionEvidence(digest, created_at, candidate, instance_arn), ""


def _time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None
