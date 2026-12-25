import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import ServiceUnavailableError
from app.db.session import get_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(LiveResponse):
    database: Literal["ok"] = "ok"
    schema_revision: str


@router.get("/live")
def live() -> LiveResponse:
    """Tiến trình còn phản hồi. Không kiểm tra database."""
    return LiveResponse()


@router.get("/ready")
def ready(request: Request, session: Annotated[Session, Depends(get_session)]) -> ReadyResponse:
    """Database truy cập được và schema đúng phiên bản mã nguồn đang chạy."""
    expected = request.app.state.schema_head
    try:
        found = session.scalars(text("SELECT version_num FROM alembic_version")).all()
    except SQLAlchemyError as error:
        logger.error("readiness check failed", extra={"error_type": type(error).__name__})
        raise ServiceUnavailableError("Database is unavailable or not migrated") from None
    if found != [expected]:
        logger.error("schema revision mismatch", extra={"found": found, "expected": expected})
        raise ServiceUnavailableError("Database schema is not at the expected revision")
    return ReadyResponse(schema_revision=expected)
