"""Loại bí mật khỏi dữ liệu AWS trước khi lưu.

Access key ID được thay bằng SHA-256 để vẫn nối được các sự kiện cùng phiên.
Mọi giá trị bí mật khác bị xóa hẳn. Hàm cho cùng kết quả khi áp dụng lại.
"""

import hashlib
import re
from typing import Any

REDACTED = "[REDACTED]"
_HASHED = re.compile(r"sha256:[0-9a-f]{64}")
_ACCESS_KEY = re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{12,124}(?![A-Za-z0-9])")
_SIGNED_URL_PARAM = re.compile(
    r"(x-amz-(?:signature|security-token|credential)=)[^&\s\"']+", re.IGNORECASE
)
_SECRET_KEYS = frozenset(
    {
        "authorization",
        "clientsecret",
        "password",
        "privatekey",
        "secret",
        "secretaccesskey",
        "secretstring",
        "securitytoken",
        "sessiontoken",
        "signature",
        "token",
        "userdata",
        "xamzcredential",
        "xamzsecuritytoken",
        "xamzsignature",
    }
)


def hash_access_key(value: str) -> str:
    return f"sha256:{hashlib.sha256(value.encode()).hexdigest()}"


def _redact_text(text: str) -> str:
    text = _SIGNED_URL_PARAM.sub(rf"\1{REDACTED}", text)
    return _ACCESS_KEY.sub(lambda match: hash_access_key(match.group()), text)


def redact(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {_redact_text(str(key)): _redact_member(key, item) for key, item in value.items()}
    return value


def _redact_member(key: str, value: Any) -> Any:
    if value is None:
        return None
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    if normalized in _SECRET_KEYS:
        return REDACTED
    if normalized == "accesskeyid" and isinstance(value, str) and value:
        return value if _HASHED.fullmatch(value) else hash_access_key(value)
    return redact(value)
