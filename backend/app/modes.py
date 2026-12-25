"""Hai chế độ hoạt động, mỗi chế độ một database.

Database ghi nhớ chế độ ở lần khởi tạo đầu tiên. Từ đó dataset sai loại bị từ chối khi tạo, nên
dữ liệu và thống kê của Demo và AWS Live không thể nằm chung một chỗ.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConfigurationError
from app.db.models import Dataset, DataStatus, SystemSettings

ALLOWED = {
    "demo": frozenset({DataStatus.SYNTHETIC, DataStatus.SIMULATED}),
    "live": frozenset({DataStatus.UNKNOWN, DataStatus.VERIFIED}),
}
# Trạng thái mặc định cho dữ liệu import trong từng chế độ.
IMPORT_STATUS = {"demo": DataStatus.SYNTHETIC, "live": DataStatus.UNKNOWN}


def database_mode(session: Session) -> str | None:
    """None khi database chưa được gán chế độ, chỉ gặp trong kiểm thử."""
    return session.get_one(SystemSettings, SystemSettings.SINGLETON).app_mode


def require_allowed(session: Session, status: DataStatus) -> None:
    mode = database_mode(session)
    if mode is not None and status not in ALLOWED[mode]:
        raise ConfigurationError(f"{status} data is not allowed in {mode} mode")


def claim_database(session: Session, mode: str) -> None:
    """Gán chế độ cho database, hoặc từ chối nếu nó đang thuộc chế độ khác."""
    row = session.get_one(SystemSettings, SystemSettings.SINGLETON, with_for_update=True)
    if row.app_mode is None:
        wrong = session.scalars(
            select(Dataset.name).where(Dataset.data_status.not_in(ALLOWED[mode])).limit(5)
        ).all()
        if wrong:
            raise ConfigurationError(
                f"This database already holds datasets that do not belong to {mode} mode: "
                f"{', '.join(wrong)}. Use another POSTGRES_DB"
            )
        row.app_mode = mode
        session.flush()
    elif row.app_mode != mode:
        raise ConfigurationError(f"This database belongs to {row.app_mode} mode, not {mode}")
