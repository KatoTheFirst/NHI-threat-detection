"""Lỗi nghiệp vụ dùng chung. Không phụ thuộc FastAPI."""


class AppError(Exception):
    status_code = 500
    code = "internal_error"
    message = "Internal server error"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.message
        super().__init__(self.message)


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    message = "Resource not found"


class InvalidInputError(AppError):
    status_code = 422
    code = "validation_error"
    message = "Invalid input"


class UnauthenticatedError(AppError):
    status_code = 401
    code = "unauthenticated"
    message = "A valid bearer token is required"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    message = "Not allowed"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    message = "Resource conflicts with existing data"


class ConfigurationError(AppError):
    code = "configuration_error"
    message = "Invalid configuration"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"
    message = "Service is not ready"
