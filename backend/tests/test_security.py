"""Kiểm thử bảo mật của chính sản phẩm. Kiểm tra trên container: scripts/system_checks.py."""

import json
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.db.models import DataStatus
from app.db.session import build_session_factory
from app.main import create_app
from app.repository import create_dataset
from tests.test_api import restore_logging  # noqa: F401

TOKEN = "synthetic-admin-token-0123456789abcdef"
PUBLIC = {
    ("GET", "/api/v1/health/live"),
    ("GET", "/api/v1/health/ready"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),
}


@pytest.fixture(scope="module")
def app(settings):
    return create_app(settings.model_copy(update={"api_admin_token": SecretStr(TOKEN)}))


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def operations(app):
    """Mọi thao tác trong OpenAPI, để API thêm sau này cũng bị kiểm tra."""
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            yield method.upper(), re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path), path


def test_every_operation_needs_authentication(app, client):
    checked = 0
    for method, url, path in operations(app):
        if (method, path) in PUBLIC:
            continue
        response = client.request(method, url, params={"dataset": "x"}, json={})
        assert response.status_code == 401, f"{method} {path}: {response.status_code}"
        checked += 1
    assert checked >= 25


def test_every_cookie_write_needs_the_csrf_header(app, client):
    client.post("/api/v1/auth/login", json={"token": TOKEN})
    writes = [
        (method, url, path)
        for method, url, path in operations(app)
        if method != "GET" and (method, path) not in PUBLIC
    ]
    assert len(writes) >= 8
    for method, url, path in writes:
        response = client.request(method, url, params={"dataset": "x"}, json={})
        assert response.status_code == 403, f"{method} {path}: {response.status_code}"


HOSTILE = [
    "' OR '1'='1",
    "x'; DROP TABLE alerts; --",
    "%00",
    "../../etc/passwd",
    "<script>alert(1)</script>",
    "\u202e",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_text_is_only_data(client, engine, text):
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    with build_session_factory(engine)() as session:
        name = f"security-{uuid.uuid4()}"
        create_dataset(session, name, DataStatus.SYNTHETIC)
        session.commit()
    assert client.get("/api/v1/identities", params={"dataset": text}).status_code == 404
    found = client.get("/api/v1/identities", params={"dataset": name, "q": text})
    assert (found.status_code, found.json()["items"]) == (200, [])
    assert client.get("/api/v1/alerts", params={"dataset": name}).status_code == 200


def test_nul_byte_in_a_query_is_not_a_server_error(client):
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    for path, params in (
        ("/api/v1/identities", {"dataset": "a\x00b"}),
        ("/api/v1/overview", {"dataset": "a\x00b"}),
    ):
        response = client.get(path, params=params)
        assert response.status_code in (404, 422), f"{path}: {response.status_code}"


@pytest.mark.parametrize("text", ["a\x00b", "\ud800"])
def test_unstorable_text_in_a_body_is_not_a_server_error(client, text):
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    body = json.dumps({"token": text})  # giữ nguyên dạng thoát \\u0000 và \\ud800
    headers = {"Content-Type": "application/json"}
    assert client.post("/api/v1/auth/login", content=body, headers=headers).status_code in (
        401,
        422,
    )
    url = f"/api/v1/identities/{uuid.uuid4()}/profiles"
    response = client.post(url, content=json.dumps({"purpose": text}), headers=headers)
    assert response.status_code in (404, 422), response.status_code
    response = client.patch(
        f"/api/v1/alerts/{uuid.uuid4()}",
        content=json.dumps({"status": "reviewing", "reason": text, "revision": 1}),
        headers=headers,
    )
    assert response.status_code == 422


def test_token_never_reaches_logs_or_responses(client, capsys):
    from app.core.logging import configure_logging

    configure_logging("DEBUG")
    good = client.post("/api/v1/auth/login", json={"token": TOKEN})
    bad = client.post("/api/v1/auth/login", json={"token": f"{TOKEN}x"})
    broken = client.post("/api/v1/auth/login", json={"token": TOKEN, "extra": TOKEN})
    seen = client.get("/api/v1/settings")
    assert [r.status_code for r in (good, bad, broken, seen)] == [200, 401, 422, 200]
    output = capsys.readouterr()
    everything = output.out + output.err + "".join(r.text for r in (good, bad, broken, seen))
    assert TOKEN not in everything
    assert TOKEN not in json.dumps(dict(good.headers))


def test_settings_expose_no_secret_field(client):
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    text = client.get("/api/v1/settings").text.lower()
    for word in ("password", "secret", "access_key", "session_token"):
        assert word not in text


def test_no_route_can_change_aws():
    from app.aws.access import ALLOWED_OPERATIONS

    reads = ("Get", "List", "Describe", "Head")
    assert all(name.startswith(reads) for _, name in ALLOWED_OPERATIONS)
