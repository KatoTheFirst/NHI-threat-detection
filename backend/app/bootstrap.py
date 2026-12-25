"""Chuẩn bị database trước khi các dịch vụ chạy: `python -m app.bootstrap`.

Tạo database của chế độ nếu chưa có, chạy migration, gán chế độ, và ở Demo Mode nạp dataset
Synthetic trong lần đầu. Chạy lại nhiều lần không đổi gì.
"""

import logging
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.core.validation import config_problems, settings_or_exit
from app.db.models import Dataset
from app.db.session import build_engine, build_session_factory
from app.demo import load_demo
from app.main import ALEMBIC_INI
from app.modes import claim_database

logger = logging.getLogger(__name__)


def ensure_database(settings: Settings) -> None:
    admin = build_engine(settings.maintenance_url).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            name = settings.database_name
            query = text("SELECT 1 FROM pg_database WHERE datname = :name")
            if connection.scalar(query, {"name": name}) is None:
                quoted = connection.dialect.identifier_preparer.quote_identifier(name)
                connection.execute(text(f"CREATE DATABASE {quoted}"))
                logger.info("database created", extra={"mode": settings.app_mode})
    finally:
        admin.dispose()


def prepare(settings: Settings) -> None:
    ensure_database(settings)
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = settings.database_url
    command.upgrade(config, "head")
    engine = build_engine(settings.database_url)
    try:
        with build_session_factory(engine)() as session:
            claim_database(session, settings.app_mode)
            session.commit()
            if settings.app_mode == "demo" and not session.scalar(select(Dataset.id).limit(1)):
                load_demo(session, settings.demo_dataset)
                logger.info("synthetic demo dataset loaded")
    finally:
        engine.dispose()


def main() -> int:
    settings = settings_or_exit()
    configure_logging(settings.log_level)
    for problem in config_problems(settings):
        logger.warning("configuration problem", extra={"problem": str(problem)})
    try:
        prepare(settings)
    except AppError as error:
        print(f"{error.code}: {error.message}", file=sys.stderr)
        return 2
    except SQLAlchemyError as error:
        # Không in thông điệp gốc vì có thể chứa địa chỉ và tên người dùng của database.
        logger.error("database preparation failed", extra={"error_type": type(error).__name__})
        return 1
    logger.info("database ready", extra={"mode": settings.app_mode})
    return 0


if __name__ == "__main__":
    sys.exit(main())
