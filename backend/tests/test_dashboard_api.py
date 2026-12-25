"""API của dashboard, chạy trên dataset demo do pipeline thật tạo ra."""

import uuid

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app import runtime_settings
from app.api.auth import COOKIE, _sign
from app.cli import main
from app.core.errors import ConflictError
from app.db.models import Dataset, DataStatus, Incident
from app.db.session import build_session_factory
from app.demo import load_demo
from app.main import create_app
from app.repository import create_dataset
from tests.test_api import restore_logging  # noqa: F401

TOKEN = "synthetic-admin-token-0123456789abcdef"
DEMO = "demo-test"
WRITE = {"X-NHI-Request": "1"}


@pytest.fixture(scope="module")
def demo(engine):
    with build_session_factory(engine)() as session:
        return load_demo(session, DEMO)


@pytest.fixture
def app(settings):
    changes = {"api_admin_token": SecretStr(TOKEN), "aws_expected_account_id": "111122223333"}
    return create_app(settings.model_copy(update=changes))


@pytest.fixture
def client(app):
    """Đăng nhập như trình duyệt, không gửi bearer token."""
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/login", json={"token": TOKEN}).status_code == 200
        yield client


def get(client, path, **params):
    response = client.get(f"/api/v1/{path}", params=params)
    assert response.status_code == 200, response.text
    return response.json()


# Phiên đăng nhập


def test_login_sets_a_cookie_that_scripts_cannot_read(app):
    with TestClient(app) as client:
        assert client.get("/api/v1/auth/session").status_code == 401
        bad = client.post("/api/v1/auth/login", json={"token": "x" * 40})
        assert bad.status_code == 401 and not bad.cookies
        good = client.post("/api/v1/auth/login", json={"token": TOKEN})
        header = good.headers["set-cookie"]
        assert "HttpOnly" in header and "SameSite=strict" in header
        assert TOKEN not in header and TOKEN not in good.text
        assert client.get("/api/v1/auth/session").json() == {"actor": "local-admin"}
        client.post("/api/v1/auth/logout")
        assert client.get("/api/v1/auth/session").status_code == 401


@pytest.mark.parametrize(
    "cookie",
    [
        "",
        "x",
        "9999999999.bad",
        "abc." + _sign(TOKEN.encode(), "9"),
        f"1.{_sign(TOKEN.encode(), '1')}",
    ],
)
def test_forged_or_expired_session_is_rejected(app, cookie):
    with TestClient(app, cookies={COOKIE: cookie}) as client:
        assert client.get("/api/v1/auth/session").status_code == 401


def test_cookie_writes_need_the_csrf_header(client):
    current = get(client, "settings")
    body = {key: current[key] for key in ("collection_mode", "baseline", "revision")}
    assert client.put("/api/v1/settings", json=body).status_code == 403
    assert client.put("/api/v1/settings", json=body, headers=WRITE).status_code == 200


# Dữ liệu demo và tổng quan


def test_demo_goes_through_the_real_pipeline(demo, client, session):
    assert demo["data_status"] is DataStatus.SYNTHETIC
    assert demo["alerts.suspected_nhi_abuse"] >= 1
    assert demo["alerts.configuration_exposure"] == 1
    assert demo["alerts.attempted_scope_violation"] == 1
    assert demo["alerts.behavioral_anomaly"] >= 1
    with pytest.raises(ConflictError):
        load_demo(session, DEMO)


def test_overview_matches_the_lists(demo, client):
    found = get(client, "overview", dataset=DEMO)
    assert found["dataset"]["mode"] == "synthetic"
    assert (found["identities"], found["service_linked_identities"]) == (3, 0)
    assert (found["workloads"], found["workloads_linked"]) == (4, 4)
    alerts, cursor = [], None
    while True:
        extra = {"cursor": cursor} if cursor else {}
        page = get(client, "alerts", dataset=DEMO, limit=100, **extra)
        alerts += page["items"]
        if not (cursor := page["next_cursor"]):
            break
    assert found["alerts_by_status"]["open"] == len(alerts)
    for kind, count in found["open_alerts_by_class"].items():
        assert count == sum(item["classification"] == kind for item in alerts)
    assert len(found["event_days"]) == 30
    counted = sum(day["succeeded"] + day["denied"] for day in found["event_days"])
    assert counted == found["events"] > 0
    assert found["identities_with_alerts"][0]["name"] == "report-reader"
    assert found["identities_with_alerts"][0]["highest_priority"] == "critical"
    assert found["collection"]["aws_connected_at"] is None
    assert found["last_updated_at"]


def test_alerts_can_be_ordered_by_priority(demo, client):
    levels, cursor = [], None
    while True:
        extra = {"cursor": cursor} if cursor else {}
        page = get(client, "alerts", dataset=DEMO, order="priority", limit=3, **extra)
        levels += [item["priority"] for item in page["items"]]
        if not (cursor := page["next_cursor"]):
            break
    order = ["critical", "high", "medium", "low", "info"]
    assert levels == sorted(levels, key=order.index)
    assert len(levels) == 8 and levels[0] == "critical"


def test_every_reason_shown_on_an_alert_is_explained(demo, client):
    for item in get(client, "alerts", dataset=DEMO)["items"]:
        detail = get(client, f"alerts/{item['id']}")
        groups = detail["evidence"]["signals"] + detail["evidence"]["correlation"]["signals"]
        codes = {code for group in groups for code in group["reasons"]}
        assert codes == set(detail["reason_details"])


def test_empty_dataset_is_reported_as_empty(client, engine):
    with build_session_factory(engine)() as session:
        create_dataset(session, "empty-dashboard", DataStatus.UNKNOWN)
        session.commit()
    found = get(client, "overview", dataset="empty-dashboard")
    assert found["dataset"]["mode"] == "imported"
    assert (found["identities"], found["events"], found["event_days"]) == (0, 0, [])
    assert found["last_updated_at"] is None
    assert get(client, "events", dataset="empty-dashboard")["items"] == []
    assert client.get("/api/v1/overview?dataset=missing").status_code == 404


# Danh tính, sự kiện, hành vi


def test_identity_search_and_filters(demo, client):
    def names(**params):
        items = get(client, "identities", dataset=DEMO, **params)["items"]
        return {item["name"] for item in items}

    assert names() == {"report-reader", "backup-writer", "legacy-sync"}
    assert names(q="READER") == {"report-reader"}
    assert names(q="%") == set()  # không phải ký tự đại diện
    assert names(has_profile=False) == {"legacy-sync"}
    assert names(has_open_alerts=True) == {"report-reader", "backup-writer"}
    [row] = get(client, "identities", dataset=DEMO, q="report")["items"]
    assert (row["workloads"], row["highest_priority"], row["has_baseline"]) == (2, "critical", True)
    [draft] = get(client, "identities", dataset=DEMO, q="legacy")["items"]
    assert draft["has_draft_profile"] and not draft["has_profile"]


def identity(client, name):
    return get(client, "identities", dataset=DEMO, q=name)["items"][0]["id"]


def test_policies_and_behavior(demo, client):
    key = identity(client, "report-reader")
    policies = get(client, f"identities/{key}/policies")
    assert {item["policy_type"] for item in policies} == {"trust", "inline"}

    segments = get(client, f"identities/{key}/behavior")
    segment = next(item for item in segments if item["events"])
    assert segment["workload_arn"].endswith("a001")
    assert segment["baseline"]["status"] == "approved"
    apis = {row["value"]: row for row in segment["values"]["apis"]}
    assert apis["s3.amazonaws.com:DeleteObject"]["is_new"] is True
    assert apis["s3.amazonaws.com:GetObject"]["is_new"] is False
    reads = next(row for row in segment["hours"] if row["api"].endswith("GetObject"))
    assert reads["baseline_median"][1] == 20
    assert reads["current_max"][14] == 45

    # Chưa có baseline thì không nói gì về tính mới.
    [other] = get(client, f"identities/{identity(client, 'legacy-sync')}/behavior")
    assert other["baseline"] is None
    assert {row["is_new"] for row in other["values"]["apis"]} == {None}


def test_events_link_to_the_stored_record(demo, client):
    first = get(client, "events", dataset=DEMO, outcome="denied", limit=2)
    assert len(first["items"]) == 2
    second = get(client, "events", dataset=DEMO, outcome="denied", cursor=first["next_cursor"])
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    event_id = first["items"][0]["event_id"]
    record = get(client, f"events/{event_id}", dataset=DEMO)
    assert record["payload"]["eventID"] == event_id
    assert record["payload"]["userIdentity"]["accessKeyId"].startswith("sha256:")
    assert client.get(f"/api/v1/events/{uuid.uuid4()}?dataset={DEMO}").status_code == 404


def test_datasets_are_listed_with_their_mode(demo, client):
    modes = {item["name"]: item["mode"] for item in get(client, "datasets")}
    assert modes[DEMO] == "synthetic"


def test_incident_groups_the_burst_and_the_deletes(demo, session):
    dataset = session.scalar(select(Dataset).where(Dataset.name == DEMO))
    incidents = session.scalars(select(Incident).where(Incident.dataset_id == dataset.id))
    assert max(incident.alert_count for incident in incidents) >= 3


# Cài đặt


def test_settings_hide_the_account_and_validate(client, engine, settings, monkeypatch, capsys):
    current = get(client, "settings")
    assert current["connection"]["account"] == "********3333"
    assert "111122223333" not in str(current)
    assert current["aws_active"] is False

    def put(**changes):
        body = {key: current[key] for key in ("collection_mode", "baseline", "revision")}
        return client.put("/api/v1/settings", json={**body, **changes}, headers=WRITE)

    assert put(baseline={**current["baseline"], "z_threshold": 0}).status_code == 422
    assert put(aws_secret_access_key="x").status_code == 422
    changed = put(collection_mode="offline", baseline={**current["baseline"], "min_events": 50})
    assert changed.json()["updated_by"] == "local-admin"
    assert put().status_code == 409  # revision cũ
    with build_session_factory(engine)() as session:
        assert runtime_settings.baseline_params(session)["min_events"] == 50

    # offline chặn lệnh thu thập kể cả khi .env đã bật.
    monkeypatch.setattr("app.cli.configure_logging", lambda *_: None)
    enabled = settings.model_copy(update={"aws_collection_enabled": True})
    assert main(["inventory", "--dataset", "x"], enabled) == 2
    assert "offline" in capsys.readouterr().err

    current = get(client, "settings")
    restored = put(collection_mode="aws", baseline=current["baseline_defaults"])
    assert restored.status_code == 200
