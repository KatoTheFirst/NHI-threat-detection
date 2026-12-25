"""Xác thực một vai trò quản trị bằng token tĩnh. Phân quyền nhiều vai trò thuộc phase sau."""

import hmac
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import ServiceUnavailableError, UnauthenticatedError

_bearer = HTTPBearer(auto_error=False)


def require_admin(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """Trả tên người thao tác lấy từ cấu hình máy chủ, không lấy từ nội dung yêu cầu."""
    settings = request.app.state.settings
    if settings.api_admin_token is None:
        raise ServiceUnavailableError("Set API_ADMIN_TOKEN to enable this API")
    expected = settings.api_admin_token.get_secret_value().encode()
    given = credentials.credentials.encode() if credentials else b""
    if not hmac.compare_digest(given, expected):
        raise UnauthenticatedError()
    return settings.api_admin_ref


Admin = Annotated[str, Depends(require_admin)]
