"""Cấu hình đọc từ biến môi trường hoặc tệp .env ở gốc repository."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

REGION = re.compile(r"[a-z]{2,}(-[a-z]+)+-[0-9]+")
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    app_env: Literal["local", "test"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Nhận từng thành phần thay vì một URL để mật khẩu có ký tự đặc biệt không làm hỏng URL.
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = Field(default="nhi", min_length=1)
    postgres_user: str = Field(default="nhi", min_length=1)
    postgres_password: SecretStr = Field(min_length=1)

    # API quản trị tắt khi chưa đặt token. Tên người duyệt được ghi vào hồ sơ.
    api_admin_token: SecretStr | None = Field(default=None, min_length=32)
    api_admin_ref: str = Field(default="local-admin", min_length=1, max_length=128)

    session_cookie_secure: bool = False

    # Thu thập AWS tắt mặc định. Credential lấy từ provider chain của Boto3, không khai báo ở đây.
    aws_collection_enabled: bool = False
    aws_profile: str | None = None
    aws_expected_account_id: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    aws_regions: str = ""  # danh sách ngăn cách bằng dấu phẩy
    cloudtrail_bucket: str | None = None
    cloudtrail_bucket_region: str | None = None
    cloudtrail_prefix: str = ""
    cloudtrail_organization_id: str | None = Field(default=None, pattern=r"^o-[a-z0-9]{10,32}$")

    @field_validator("aws_regions")
    @classmethod
    def regions_are_valid(cls, value: str) -> str:
        if any(not REGION.fullmatch(item.strip()) for item in value.split(",") if item.strip()):
            raise ValueError("invalid AWS region")
        return value

    @property
    def region_list(self) -> list[str]:
        return list(dict.fromkeys(r.strip() for r in self.aws_regions.split(",") if r.strip()))

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
