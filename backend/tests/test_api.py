import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.errors import NotFoundError
from app.core.logging import JsonFormatter, configure_logging
from app.db.models import Dataset
from app.main import create_app
from app.schemas import IdentityInput


@pytest.fixture(autouse=True)
def restore_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers, root.level = handlers, level


@pytest.fixture
def client(settings):
    """Ứng dụng thật, thêm vài route chỉ có trong kiểm thử để gây lỗi."""
    app = create_app(settings)

    @app.post("/test/identity")
    def accept_identity(body: IdentityInput) -> dict:
        return {}

    @app.get("/test/missing")
    def missing() -> None:
        raise NotFoundError("Identity not found")

    @app.get("/test/crash")
    def crash() -> None:
        raise RuntimeError("SENSITIVE")

    @app.get("/test/integrity")
    def integrity() -> None:
        with app.state.session_factory() as session:
            session.add_all([Dataset(name="SENSITIVE"), Dataset(name="SENSITIVE")])
            session.flush()

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_health(client):
    live = client.get("/api/v1/health/live")
    ready = client.get("/api/v1/health/ready")
    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"
    assert ready.headers["X-Request-ID"]


def test_not_ready_when_database_is_unreachable(settings):
    broken = settings.model_copy(update={"postgres_host": "127.0.0.1", "postgres_port": 1})
    with TestClient(create_app(broken)) as client:
        assert client.get("/api/v1/health/live").status_code == 200
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"
    assert settings.postgres_user not in response.json()["message"].split()


def test_not_ready_before_migration_or_at_wrong_revision(make_database):
    with make_database() as empty, TestClient(create_app(empty)) as client:
        assert client.get("/api/v1/health/ready").status_code == 503
        with client.app.state.session_factory.begin() as session:
            session.execute(text("CREATE TABLE alembic_version (version_num text)"))
            session.execute(text("INSERT INTO alembic_version VALUES ('outdated')"))
        assert client.get("/api/v1/health/ready").status_code == 503


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/nowhere", 404, "not_found"),
        ("/test/missing", 404, "not_found"),
        ("/test/integrity", 409, "conflict"),
        ("/test/crash", 500, "internal_error"),
    ],
)
def test_errors_share_one_format_and_hide_internals(client, path, status, code):
    response = client.get(path)
    body = response.json()
    assert (response.status_code, body["code"]) == (status, code)
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert "SENSITIVE" not in response.text


def test_invalid_body_returns_location_without_echoing_value(client):
    response = client.post("/test/identity", json={"account_id": "SENSITIVE", "arn": "x"})
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert {tuple(item["loc"]) for item in response.json()["details"]} == {
        ("body", "account_id"),
        ("body", "arn"),
    }
    assert "SENSITIVE" not in response.text


def test_request_log_is_json_without_query_string(client, capsys):
    configure_logging("INFO")  # gắn lại stdout mà capsys đang giữ
    response = client.get("/api/v1/health/live?token=SENSITIVE")
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    entry = next(line for line in lines if line["message"] == "request completed")
    assert entry["path"] == "/api/v1/health/live"
    assert entry["status"] == 200
    assert entry["request_id"] == response.headers["X-Request-ID"]
    assert "SENSITIVE" not in json.dumps([e for e in lines if e["logger"].startswith("app")])


def test_exception_message_is_not_logged():
    try:
        raise RuntimeError("SENSITIVE")
    except RuntimeError:
        import sys

        record = logging.LogRecord("t", logging.ERROR, "f", 1, "failed", (), sys.exc_info())
    output = JsonFormatter().format(record)
    assert "SENSITIVE" not in output
    assert json.loads(output)["exception"] == "RuntimeError"
