import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.analysis.profiles import effective_profile, parse_profile
from app.core.errors import InvalidInputError
from app.db.models import BusinessProfile, DataStatus
from app.db.session import build_session_factory
from app.main import create_app
from app.repository import DatasetRepository, create_dataset
from tests.test_api import restore_logging  # noqa: F401

TOKEN = "synthetic-admin-token-0123456789abcdef"
ROLE = "arn:aws:iam::111122223333:role/lab/reader"
SCOPE = {"action": "s3:GetObject", "bucket": "synthetic-example-bucket", "prefix": "reports/"}
BODY = {"purpose": "Đọc báo cáo", "scopes": [SCOPE]}

YAML = f"""
identity_arn: {ROLE}
purpose: Đọc báo cáo hằng ngày
scopes:
  - {{action: "s3:GetObject", bucket: synthetic-example-bucket, prefix: reports/}}
approved_cidrs: [192.0.2.0/24]
valid_from: 2026-01-01T00:00:00Z
"""


@pytest.fixture
def client(settings):
    changes = {"api_admin_token": SecretStr(TOKEN), "api_admin_ref": "synthetic-reviewer"}
    app = create_app(settings.model_copy(update=changes))
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(app, headers=headers) as client:
        yield client


@pytest.fixture
def identity(engine):
    """Dataset riêng cho mỗi ca vì API tự commit."""
    with build_session_factory(engine)() as session:
        dataset = create_dataset(session, f"profiles-{uuid.uuid4()}", DataStatus.SYNTHETIC)
        repository = DatasetRepository(session, dataset.id)
        identity = repository.get_or_create_identity(
            "111122223333", ROLE, "AROASYNTHETICEXAMPLE1", "reader"
        )
        session.commit()
        identity.dataset_name = dataset.name
        return identity


def create(client, identity, **changes):
    response = client.post(f"/api/v1/identities/{identity.id}/profiles", json={**BODY, **changes})
    assert response.status_code == 201, response.text
    return response.json()


def approve(client, profile, **changes):
    body = {"revision": profile["revision"], **changes}
    return client.post(f"/api/v1/profiles/{profile['id']}/approve", json=body)


def test_every_route_requires_the_token(client, settings, identity):
    paths = ["/identities?dataset=x", f"/identities/{identity.id}/permissions"]
    for path in paths:
        for header in ("", "Bearer wrong", f"Basic {TOKEN}"):
            response = client.get(f"/api/v1{path}", headers={"Authorization": header})
            assert (response.status_code, response.json()["code"]) == (401, "unauthenticated")
    with TestClient(create_app(settings.model_copy(update={"api_admin_token": None}))) as disabled:
        assert disabled.get("/api/v1/identities?dataset=x").status_code == 503


def test_draft_edit_and_approve(client, identity, engine):
    draft = create(client, identity)
    assert (draft["status"], draft["version"], draft["origin"]) == ("draft", 1, "declared")
    now = datetime.now(UTC)
    with build_session_factory(engine)() as session:
        assert effective_profile(session, identity.id, now + timedelta(days=1)) is None

    url = f"/api/v1/profiles/{draft['id']}"
    edited = client.put(url, json={**BODY, "purpose": "Mới", "revision": 1}).json()
    assert (edited["revision"], edited["purpose"]) == (2, "Mới")
    assert approve(client, draft).status_code == 409  # người duyệt đang xem bản cũ

    approved = approve(client, edited).json()
    assert approved["status"] == "approved"
    assert approved["approver_ref"] == "synthetic-reviewer"
    assert client.put(url, json={**BODY, "revision": 2}).status_code == 409
    with build_session_factory(engine)() as session:
        found = effective_profile(session, identity.id, datetime.now(UTC))
        assert str(found.id) == draft["id"]


def test_client_cannot_set_approval_fields(client, identity):
    url = f"/api/v1/identities/{identity.id}/profiles"
    for extra in ({"status": "approved"}, {"approver_ref": "x"}, {"origin": "declared"}):
        assert client.post(url, json={**BODY, **extra}).status_code == 422


def test_approval_needs_purpose_and_scope(client, identity):
    assert approve(client, create(client, identity, purpose="  ")).status_code == 409
    assert approve(client, create(client, identity, scopes=[])).status_code == 409


def test_new_version_replaces_the_current_one(client, identity, engine):
    first = approve(client, create(client, identity)).json()
    second = create(client, identity)
    assert second["version"] == 2
    assert approve(client, second).status_code == 409
    second = approve(client, second, replace_current=True).json()
    first = client.get(f"/api/v1/profiles/{first['id']}").json()
    assert first["status"] == "retired"
    assert first["valid_to"] == second["valid_from"]
    # Sự kiện cũ vẫn được xét bằng hồ sơ có hiệu lực lúc đó.
    with build_session_factory(engine)() as session:
        before = datetime.fromisoformat(first["valid_from"])
        assert effective_profile(session, identity.id, before).version == 1


def test_retire(client, identity):
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for start in (None, future):  # kể cả thu hồi trước khi có hiệu lực
        profile = approve(client, create(client, identity, valid_from=start)).json()
        retired = client.post(f"/api/v1/profiles/{profile['id']}/retire")
        assert retired.json()["status"] == "retired"
        assert client.post(f"/api/v1/profiles/{profile['id']}/retire").status_code == 409
    assert approve(client, create(client, identity)).status_code == 200


def test_database_blocks_overlapping_approvals(client, identity, engine):
    from sqlalchemy.exc import IntegrityError

    approve(client, create(client, identity))
    second = create(client, identity)
    with build_session_factory(engine)() as session:
        profile = session.get(BusinessProfile, uuid.UUID(second["id"]))
        profile.status, profile.approver_ref = "approved", "x"
        profile.approved_at = profile.valid_from = datetime.now(UTC)
        with pytest.raises(IntegrityError, match="ex_business_profiles_effective_period"):
            session.flush()


@pytest.mark.parametrize("media", ["application/yaml", "application/json"])
def test_import(client, identity, media):
    import json

    data = YAML if media.endswith("yaml") else json.dumps({**BODY, "identity_arn": ROLE})
    url = f"/api/v1/profiles/import?dataset={identity.dataset_name}"
    response = client.post(url, content=data.encode(), headers={"Content-Type": media})
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "draft"
    assert response.json()["scopes"][0]["prefix"] == "reports/"


def test_import_for_unknown_identity(client, identity):
    data = YAML.replace("lab/reader", "missing").encode()
    url = f"/api/v1/profiles/import?dataset={identity.dataset_name}"
    response = client.post(url, content=data, headers={"Content-Type": "application/yaml"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "a: &x 1\nb: *x",
        "purpose: a\npurpose: b",
        "!!python/object/apply:os.system ['x']",
        YAML + "status: approved\n",
        YAML.replace("192.0.2.0/24", "192.0.2.5/24"),
        YAML.replace("s3:GetObject", "s3:*"),
        YAML.replace("2026-01-01T00:00:00Z", "2026-01-01"),
        YAML.replace(ROLE, "reader"),
        YAML + "x" * 300_000,
    ],
)
def test_bad_import_is_rejected(text):
    with pytest.raises(InvalidInputError):
        parse_profile(text.encode(), "yaml")


@pytest.mark.parametrize(
    "scope",
    [
        {**SCOPE, "utc_hour_start": 8},
        {**SCOPE, "utc_hour_start": 8, "utc_hour_end": 8},
        {**SCOPE, "action": "s3:ListBucket"},
        {**SCOPE, "workload_arn": "arn:aws:ec2:us-east-1:111122223333:instance/i-00000001"},
    ],
)
def test_invalid_scope(client, identity, scope):
    url = f"/api/v1/identities/{identity.id}/profiles"
    assert client.post(url, json={**BODY, "scopes": [scope]}).status_code == 422


def test_identity_listing_is_paged_and_limited_to_dataset(client, identity, engine):
    with build_session_factory(engine)() as session:
        repository = DatasetRepository(session, identity.dataset_id)
        for name in ("a", "b"):
            arn = f"arn:aws:iam::111122223333:role/{name}"
            repository.get_or_create_identity("111122223333", arn, None, name)
        session.commit()
    names, cursor = [], ""
    while True:
        url = f"/api/v1/identities?dataset={identity.dataset_name}&limit=2{cursor}"
        page = client.get(url).json()
        names += [item["name"] for item in page["items"]]
        if not page["next_cursor"]:
            break
        cursor = f"&cursor={page['next_cursor']}"
    assert sorted(names) == ["a", "b", "reader"]


def test_suggestion_without_data_is_refused(client, identity):
    response = client.post(f"/api/v1/identities/{identity.id}/profiles/suggest")
    assert response.status_code == 409


def test_profiles_are_kept_per_version(client, identity, engine):
    create(client, identity)
    create(client, identity)
    listed = client.get(f"/api/v1/identities/{identity.id}/profiles").json()
    assert [item["version"] for item in listed] == [2, 1]
    with build_session_factory(engine)() as session:
        query = select(BusinessProfile).where(BusinessProfile.identity_id == identity.id)
        assert len(list(session.scalars(query))) == 2
