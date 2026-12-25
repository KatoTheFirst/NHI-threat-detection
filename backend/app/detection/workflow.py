"""Xử lý cảnh báo bởi con người. Không có bước nào thay đổi AWS."""

from pydantic import Field, model_validator
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.db.models import Alert, AlertResolution, AlertStatus
from app.detection.engine import add_history
from app.schemas import InputModel, no_nul

TRANSITIONS = {
    AlertStatus.OPEN: {AlertStatus.REVIEWING, AlertStatus.CLOSED},
    AlertStatus.REVIEWING: {AlertStatus.OPEN, AlertStatus.CLOSED},
    AlertStatus.CLOSED: {AlertStatus.OPEN},
}


class StatusChange(InputModel):
    status: AlertStatus
    reason: str = Field(min_length=1, max_length=4000)
    revision: int
    resolution: AlertResolution | None = None

    @model_validator(mode="after")
    def is_valid(self) -> "StatusChange":
        if not no_nul(self.reason).strip():
            raise ValueError("reason is required")
        if (self.status is AlertStatus.CLOSED) != (self.resolution is not None):
            raise ValueError("resolution is required when closing and only then")
        return self


def change_status(session: Session, alert: Alert, change: StatusChange, actor_ref: str) -> Alert:
    session.refresh(alert, with_for_update=True)
    if alert.revision != change.revision:
        raise ConflictError("The alert changed since it was loaded. Reload it")
    if change.status not in TRANSITIONS[alert.status]:
        raise ConflictError(f"Cannot change status from {alert.status} to {change.status}")
    alert.status, alert.resolution = change.status, change.resolution
    alert.revision += 1
    add_history(session, alert, "status", actor_ref, change.reason.strip())
    session.flush()
    return alert
