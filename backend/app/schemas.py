"""Hợp đồng đầu vào. Dữ liệu ngoài được kiểm tra tại đây trước khi vào database."""

import hashlib
import json
import re
from datetime import UTC
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

MAX_PAYLOAD_BYTES = 1024 * 1024  # kích thước sự kiện tối đa CloudTrail công bố là 1 MB
_ESCAPED_NUL = re.compile(r"(?<!\\)(?:\\\\)*\\u0000")


def canonical_json(document: dict[str, Any]) -> bytes:
    """JSON ổn định để băm. Báo ValueError với giá trị mà PostgreSQL JSONB không lưu được."""
    text = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    if _ESCAPED_NUL.search(text):
        raise ValueError("document contains a NUL character")
    return text.encode("utf-8")


def sha256_json(document: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(document)).hexdigest()


def _check_document(document: dict[str, Any]) -> dict[str, Any]:
    if len(canonical_json(document)) > MAX_PAYLOAD_BYTES:
        raise ValueError("document is too large")
    return document


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("value contains a NUL character")
    return value


UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
AccountId = Annotated[str, StringConstraints(pattern=r"^[0-9]{12}\z")]
JsonDocument = Annotated[dict[str, Any], AfterValidator(_check_document)]
RoleArn = Annotated[
    str,
    StringConstraints(
        pattern=r"^arn:aws[a-z-]*:iam::[0-9]{12}:role/[\x21-\x7e]+\z", max_length=2048
    ),
]


def _text(max_length: int) -> Any:
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
        AfterValidator(_no_nul),
    ]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class IdentityInput(InputModel):
    account_id: AccountId
    arn: RoleArn
    aws_unique_id: Annotated[str, StringConstraints(pattern=r"^AROA[A-Z0-9]{1,124}\z")] | None = (
        None
    )

    @model_validator(mode="after")
    def arn_matches_account(self) -> Self:
        if self.arn.split(":")[4] != self.account_id:
            raise ValueError("arn belongs to a different account")
        return self

    @property
    def name(self) -> str:
        return self.arn.rsplit("/", 1)[1]


class RawEventInput(InputModel):
    """account_id là account nhận sự kiện (recipientAccountId), có thể khác account gọi."""

    account_id: AccountId
    event_id: UUID
    occurred_at: UtcDatetime
    source: _text(64)
    source_ref: _text(2048) = Field(description="Vị trí bản ghi trong nguồn, phục vụ provenance")
    payload: JsonDocument

    @model_validator(mode="after")
    def payload_matches_envelope(self) -> Self:
        expected = {"eventID": str(self.event_id), "recipientAccountId": self.account_id}
        for key, value in expected.items():
            if key in self.payload and str(self.payload[key]).lower() != value:
                raise ValueError(f"payload {key} does not match the envelope")
        return self
