"""Kiểm tra cấu hình khi khởi động. Thông báo chỉ nêu tên biến, không nêu giá trị."""

import sys
from dataclasses import dataclass
from typing import Literal, NoReturn

from pydantic import ValidationError

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class Problem:
    level: Literal["error", "warning"]
    variable: str
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.variable}: {self.message}"


def config_problems(settings: Settings) -> list[Problem]:
    """Các giá trị hợp lệ khi đứng riêng nhưng thiếu hoặc mâu thuẫn khi đi cùng nhau."""
    found = []

    def add(level, variable, message) -> None:
        found.append(Problem(level, variable, message))

    if settings.api_admin_token is None:
        add("error", "API_ADMIN_TOKEN", "not set, nobody can sign in to the dashboard")
    if settings.app_mode == "demo":
        if settings.aws_collection_enabled:
            add("warning", "AWS_COLLECTION_ENABLED", "ignored in demo mode")
        return found
    if not settings.aws_collection_enabled:
        return found
    if settings.aws_expected_account_id is None:
        add("error", "AWS_EXPECTED_ACCOUNT_ID", "required when AWS collection is enabled")
    if not settings.region_list:
        add("error", "AWS_REGIONS", "required when AWS collection is enabled")
    if settings.cloudtrail_bucket is None:
        add("warning", "CLOUDTRAIL_BUCKET", "not set, only IAM and EC2 are collected")
        return found
    if settings.cloudtrail_since is None:
        add("error", "CLOUDTRAIL_SINCE", "required so that the first collection has a known start")
    if "us-east-1" not in settings.region_list:
        add("warning", "AWS_REGIONS", "without us-east-1 the IAM events are not collected")
    return found


def settings_or_exit() -> Settings:
    try:
        return get_settings()
    except ValidationError as error:
        names = sorted({str(item["loc"][0]).upper() for item in error.errors() if item["loc"]})
        _exit(f"Invalid or missing configuration: {', '.join(names)}. See .env.example")


def _exit(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(2)
