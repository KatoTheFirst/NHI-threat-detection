"""Chuyển lỗi thành phản hồi {code, message, request_id}."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError, InterfaceError, OperationalError
from starlette.exceptions import HTTPException

from app.core.errors import AppError, ConflictError, ServiceUnavailableError

logger = logging.getLogger(__name__)

HTTP_CODES = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    details: list[dict] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    body = {"code": code, "message": message, "request_id": request_id}
    if details:
        body["details"] = details
    headers = dict(headers or {})
    if request_id:
        headers["X-Request-ID"] = request_id
    return JSONResponse(body, status_code=status, headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return error_response(request, error.status_code, error.code, error.message)

    @app.exception_handler(HTTPException)
    def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
        code = HTTP_CODES.get(error.status_code, "http_error")
        return error_response(
            request, error.status_code, code, str(error.detail), headers=error.headers
        )

    @app.exception_handler(RequestValidationError)
    def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        # Chỉ trả vị trí và loại lỗi, không lặp lại giá trị đã gửi.
        details = [{"loc": list(e["loc"]), "type": e["type"]} for e in error.errors()]
        return error_response(request, 422, "validation_error", "Invalid request data", details)

    @app.exception_handler(IntegrityError)
    def handle_integrity_error(request: Request, error: IntegrityError) -> JSONResponse:
        logger.warning("database constraint rejected a write", extra={"sqlstate": _state(error)})
        return error_response(request, 409, ConflictError.code, ConflictError.message)

    @app.exception_handler(DataError)
    def handle_data_error(request: Request, error: DataError) -> JSONResponse:
        # Giá trị PostgreSQL không lưu được, ví dụ ký tự NUL trong tham số truy vấn.
        return error_response(request, 422, "validation_error", "Invalid request data")

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    def handle_database_error(request: Request, error: OperationalError) -> JSONResponse:
        logger.error("database operation failed", extra={"sqlstate": _state(error)})
        unavailable = ServiceUnavailableError
        return error_response(request, 503, unavailable.code, unavailable.message)

    @app.exception_handler(Exception)
    def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # Uvicorn ghi traceback qua JsonFormatter vì Starlette ném lại lỗi này.
        return error_response(request, 500, AppError.code, AppError.message)


def _state(error: IntegrityError | OperationalError | InterfaceError) -> str | None:
    return getattr(error.orig, "sqlstate", None)
