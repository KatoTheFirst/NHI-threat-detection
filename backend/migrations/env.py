from alembic import context

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db import models  # noqa: F401  (đăng ký bảng vào metadata)
from app.db.base import Base
from app.db.session import build_engine

if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported")

# Kiểm thử truyền URL của database tạm. Bình thường URL lấy từ cấu hình.
url = context.config.attributes.get("database_url")
if url is None:
    settings = get_settings()
    configure_logging(settings.log_level)
    url = settings.database_url

engine = build_engine(url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
