from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(url: URL) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,  # không đưa giá trị tham số SQL vào thông báo lỗi
        connect_args={"connect_timeout": 3, "options": "-c timezone=utc"},
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def get_session(request: Request) -> Iterator[Session]:
    """Dependency FastAPI. Rollback nếu có lỗi, nơi gọi tự commit."""
    with request.app.state.session_factory() as session:
        yield session
