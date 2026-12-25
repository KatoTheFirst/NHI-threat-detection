"""Đọc nội dung một tệp log CloudTrail và đổi từng bản ghi sang RawEventInput."""

import gzip
import io
import json
import zlib
from typing import Any

from app.cloudtrail.redaction import redact

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024


class InvalidLogFileError(Exception):
    """Tệp không đọc được. Lý do là mã cố định, không chứa nội dung tệp."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def read_log(data: bytes) -> list[Any]:
    """Nhận JSON hoặc JSON.GZ, nhận biết theo nội dung thay vì đuôi tệp."""
    if len(data) > MAX_FILE_BYTES:
        raise InvalidLogFileError("too_large")
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(MAX_UNCOMPRESSED_BYTES + 1)
        except (OSError, EOFError, zlib.error):
            raise InvalidLogFileError("invalid_gzip") from None
        if len(data) > MAX_UNCOMPRESSED_BYTES:
            raise InvalidLogFileError("too_large")
    try:
        document = json.loads(data)
    except (ValueError, RecursionError):
        raise InvalidLogFileError("invalid_json") from None
    records = document.get("Records") if isinstance(document, dict) else None
    if not isinstance(records, list):
        raise InvalidLogFileError("missing_records")
    return records


def to_raw_event(record: Any, source: str, source_ref: str) -> Any:
    """Đầu vào cho RawEventInput. Trường thiếu để None và sẽ bị từ chối, không tự điền."""
    if not isinstance(record, dict):
        return record
    try:
        payload = redact(record)
    except RecursionError:
        payload = None
    return {
        "account_id": record.get("recipientAccountId"),
        "event_id": record.get("eventID"),
        "occurred_at": record.get("eventTime"),
        "source": source,
        "source_ref": source_ref,
        "payload": payload,
    }
