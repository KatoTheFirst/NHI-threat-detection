"""Mỗi lần chạy tạo database tạm riêng rồi xóa, không đụng database phát triển."""

import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Engine, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import DataStatus
from app.db.session import build_engine, build_session_factory
from app.main import ALEMBIC_INI
from app.repository import DatasetRepository, create_dataset

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_events.json"


def alembic_config(url: URL) -> Config:
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = url
    return config


@pytest.fixture(scope="session")
def make_database() -> Callable:
    server = Settings().model_copy(update={"app_mode": "live"})

    @contextmanager
    def make() -> Iterator[Settings]:
        name = f"nhi_test_{uuid.uuid4().hex}"
        admin = build_engine(server.maintenance_url).execution_options(isolation_level="AUTOCOMMIT")
        try:
            with admin.connect() as connection:
                connection.execute(text(f"CREATE DATABASE {name}"))
            try:
                yield server.model_copy(update={"postgres_db": name})
            finally:
                with admin.connect() as connection:
                    connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        finally:
            admin.dispose()

    return make


@pytest.fixture(scope="session")
def settings(make_database) -> Iterator[Settings]:
    """Database tạm đã migrate tới head."""
    with make_database() as test_settings:
        command.upgrade(alembic_config(test_settings.database_url), "head")
        yield test_settings


@pytest.fixture(scope="session")
def engine(settings) -> Iterator[Engine]:
    engine = build_engine(settings.database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine) -> Iterator[Session]:
    """Phiên được rollback sau mỗi ca."""
    with build_session_factory(engine)() as session:
        yield session


@pytest.fixture
def dataset(session):
    return create_dataset(session, f"synthetic-{uuid.uuid4()}", DataStatus.SYNTHETIC)


@pytest.fixture
def repository(session, dataset) -> DatasetRepository:
    return DatasetRepository(session, dataset.id)


@pytest.fixture
def synthetic() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert data["data_status"] == "synthetic"
    return data


@pytest.fixture
def trail_records() -> list[dict]:
    path = FIXTURE.with_name("synthetic_cloudtrail.json")
    return json.loads(path.read_text(encoding="utf-8"))["Records"]


@pytest.fixture
def committed_dataset(engine):
    """Collector tự commit, nên mỗi ca dùng dataset riêng. Database tạm bị xóa cuối phiên."""
    with build_session_factory(engine)() as session:
        dataset = create_dataset(session, f"collected-{uuid.uuid4()}", DataStatus.SYNTHETIC)
        session.commit()
        yield session, dataset
