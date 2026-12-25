"""Xác thực một vai trò quản trị. Phân quyền nhiều vai trò chưa có.

- Script dùng bearer token.
- Trình duyệt đổi token lấy cookie phiên httpOnly, nên JavaScript không đọc được bí mật nào.
  Cookie chỉ chứa thời hạn và chữ ký HMAC, khóa ký là API_ADMIN_TOKEN: đổi token thì mọi phiên
  mất hiệu lực.
"""

import hashlib
import hmac
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.core.errors import ForbiddenError, ServiceUnavailableError, UnauthenticatedError
from app.schemas import InputModel

COOKIE = "nhi_session"
SESSION_SECONDS = 8 * 3600
# Trang khác không gửi được header tùy biến nếu không có CORS, và API này không bật CORS.
CSRF_HEADER = "X-NHI-Request"

_bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/auth", tags=["auth"])


def _token(settings: Settings) -> bytes:
    if settings.api_admin_token is None:
        raise ServiceUnavailableError("Set API_ADMIN_TOKEN to enable this API")
    return settings.api_admin_token.get_secret_value().encode()


def _sign(key: bytes, expires: str) -> str:
    return hmac.new(key, f"session:{expires}".encode(), hashlib.sha256).hexdigest()


def _valid_session(key: bytes, cookie: str) -> bool:
    expires, _, signature = cookie.partition(".")
    if not hmac.compare_digest(signature.encode(), _sign(key, expires).encode()):
        return False
    return int(expires) > time.time()  # đã ký nên chắc chắn là số do máy chủ tạo


def require_admin(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """Trả tên người thao tác lấy từ cấu hình máy chủ, không lấy từ nội dung yêu cầu."""
    settings = request.app.state.settings
    key = _token(settings)
    if credentials:
        if not hmac.compare_digest(credentials.credentials.encode(), key):
            raise UnauthenticatedError()
    elif not _valid_session(key, request.cookies.get(COOKIE, "")):
        raise UnauthenticatedError()
    elif request.method not in ("GET", "HEAD") and CSRF_HEADER not in request.headers:
        raise ForbiddenError(f"Header {CSRF_HEADER} is required")
    return settings.api_admin_ref


Admin = Annotated[str, Depends(require_admin)]


class LoginInput(InputModel):
    token: SecretStr


class SessionOut(BaseModel):
    actor: str


@router.post("/login")
def login(request: Request, response: Response, body: LoginInput) -> SessionOut:
    settings = request.app.state.settings
    key = _token(settings)
    # surrogatepass: JSON cho phép ký tự thay thế đơn lẻ, encode mặc định sẽ báo lỗi 500.
    given = body.token.get_secret_value().encode("utf-8", "surrogatepass")
    if not hmac.compare_digest(given, key):
        raise UnauthenticatedError()
    expires = str(int(time.time()) + SESSION_SECONDS)
    response.set_cookie(
        COOKIE,
        f"{expires}.{_sign(key, expires)}",
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="strict",
        # Chạy cục bộ dùng HTTP. Khi đặt sau HTTPS, SESSION_COOKIE_SECURE phải là true.
        secure=settings.session_cookie_secure,
    )
    return SessionOut(actor=settings.api_admin_ref)


@router.get("/session")
def current_session(admin: Admin) -> SessionOut:
    return SessionOut(actor=admin)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")
