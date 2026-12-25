from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.baselines import router as baselines_router
from app.api.dashboard import router as dashboard_router
from app.api.detection import router as detection_router
from app.api.errors import register_error_handlers
from app.api.health import router as health_router
from app.api.middleware import RequestContextMiddleware
from app.api.profiles import router as profiles_router
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.validation import settings_or_exit
from app.db.session import build_engine, build_session_factory

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Chạy bằng `uvicorn --factory app.main:create_app`."""
    settings = settings or settings_or_exit()
    configure_logging(settings.log_level)
    engine = build_engine(settings.database_url)  # kết nối được mở khi cần, không mở ở đây

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(title="NHI Threat Detection API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.schema_head = ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_current_head()
    app.add_middleware(RequestContextMiddleware)
    register_error_handlers(app)
    app.include_router(health_router, prefix="/api/v1")
    for router in (
        auth_router,
        profiles_router,
        baselines_router,
        detection_router,
        dashboard_router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app
