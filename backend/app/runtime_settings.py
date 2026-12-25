"""Cài đặt vận hành đổi được qua API. Không chứa bí mật và không mở rộng quyền đã đặt ở .env."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field
from sqlalchemy.orm import Session

from app.analysis.behavior import PARAMS
from app.core.config import Settings
from app.core.errors import ConflictError
from app.db.models import SystemSettings
from app.schemas import InputModel


class BaselineSettings(InputModel):
    """Áp dụng cho baseline dựng sau khi đổi. Baseline đã có giữ tham số riêng của nó."""

    min_events: int = Field(default=PARAMS["min_events"], ge=10, le=10_000)
    min_active_days: int = Field(default=PARAMS["min_active_days"], ge=2, le=60)
    min_slot_samples: int = Field(default=PARAMS["min_slot_samples"], ge=3, le=60)
    z_threshold: float = Field(default=PARAMS["z_threshold"], ge=2, le=10)
    min_excess: int = Field(default=PARAMS["min_excess"], ge=1, le=10_000)
    stale_after_days: int = Field(default=PARAMS["stale_after_days"], ge=7, le=365)


class SettingsInput(InputModel):
    # offline chặn mọi lệnh gọi AWS. aws chỉ có tác dụng khi .env cũng bật thu thập.
    collection_mode: Literal["offline", "aws"]
    baseline: BaselineSettings
    revision: int


def load(session: Session) -> SystemSettings:
    """Bản ghi duy nhất, có sẵn từ migration."""
    return session.get_one(SystemSettings, SystemSettings.SINGLETON)


def baseline_params(session: Session) -> dict[str, Any]:
    chosen = BaselineSettings.model_validate(load(session).baseline)
    return {**PARAMS, **chosen.model_dump()}


def aws_allowed(session: Session, settings: Settings) -> bool:
    enabled = settings.app_mode == "live" and settings.aws_collection_enabled
    return enabled and load(session).collection_mode == "aws"


def update(session: Session, data: SettingsInput, actor_ref: str) -> SystemSettings:
    row = session.get_one(SystemSettings, SystemSettings.SINGLETON, with_for_update=True)
    if row.revision != data.revision:
        raise ConflictError("Settings were changed by someone else. Reload them")
    row.collection_mode = data.collection_mode
    row.baseline = data.baseline.model_dump()
    row.revision += 1
    row.updated_by, row.updated_at = actor_ref, datetime.now(UTC)
    session.flush()
    return row
