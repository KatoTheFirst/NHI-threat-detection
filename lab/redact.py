"""Che định danh trước khi đưa kết quả ra khỏi thư mục private."""

import re
from typing import Any

_RULES = [
    (re.compile(r"nhi-lab-[a-z0-9]{8}"), "nhi-lab-<id>"),
    (re.compile(r"(?<![0-9a-f-])[0-9]{12}(?![0-9a-f-])"), "<account>"),
    (re.compile(r"\b(AROA|AIDA|AIPA|ANPA|AKIA|ASIA)[A-Z0-9]{8,}"), r"\1<redacted>"),
    (re.compile(r"\b(i|vpc|subnet|vpce|sg|vol|eni|ami)-[0-9a-f]{8,17}\b"), r"\1-<redacted>"),
    (re.compile(r"\bsha256:[0-9a-f]{16,64}"), "sha256:<redacted>"),
    (re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])"), "<ip>"),
]


def redact(value: Any) -> Any:
    if isinstance(value, str):
        for pattern, replacement in _RULES:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {redact(key): redact(item) for key, item in value.items()}
    return value
