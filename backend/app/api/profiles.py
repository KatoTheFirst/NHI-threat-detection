"""API cho identity, quyền và hồ sơ nghiệp vụ. Mọi đường dẫn đều cần quyền quản trị."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis import profiles
from app.analysis.permissions import permission_report
from app.api.auth import Admin, require_admin
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import InvalidInputError, NotFoundError
from app.db.models import BusinessProfile, Dataset, Identity, ProfileOrigin, ProfileStatus
from app.db.session import get_session
from app.repository import DatasetRepository
from app.schemas import InputModel

router = APIRouter(tags=["profiles"], dependencies=[Depends(require_admin)])
Db = Annotated[Session, Depends(get_session)]

FORMATS = {
    "application/json": "json",
    "application/yaml": "yaml",
    "application/x-yaml": "yaml",
    "text/yaml": "yaml",
}


class OutputModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class IdentityOut(OutputModel):
    id: uuid.UUID
    arn: str
    aws_unique_id: str | None
    name: str


class IdentityPage(BaseModel):
    items: list[IdentityOut]
    next_cursor: uuid.UUID | None


class ScopeOut(OutputModel):
    action: str
    bucket: str
    prefix: str
    workload_arn: str | None
    utc_hour_start: int | None
    utc_hour_end: int | None


class ProfileOut(OutputModel):
    id: uuid.UUID
    identity_id: uuid.UUID
    version: int
    revision: int
    status: ProfileStatus
    origin: ProfileOrigin
    purpose: str
    scopes: list[ScopeOut]
    expected_workloads: list[str]
    approved_cidrs: list[str]
    approved_vpc_endpoints: list[str]
    expected_user_agents: list[str]
    valid_from: datetime | None
    valid_to: datetime | None
    approver_ref: str | None
    approved_at: datetime | None
    # Dữ liệu quan sát làm căn cứ gợi ý. Không phải phạm vi đã được xác nhận.
    suggestion_basis: dict[str, Any]


class ProfileUpdate(profiles.ProfileInput):
    revision: int


class ApproveInput(InputModel):
    revision: int
    replace_current: bool = False


def find_identity(session: Session, identity_id: uuid.UUID) -> tuple[Identity, DatasetRepository]:
    identity = session.get(Identity, identity_id)
    if identity is None:
        raise NotFoundError("Identity not found")
    return identity, DatasetRepository(session, identity.dataset_id)


def find_dataset(session: Session, name: str) -> Dataset:
    dataset = session.scalar(select(Dataset).where(Dataset.name == name))
    if dataset is None:
        raise NotFoundError("Dataset not found")
    return dataset


def _profile(session: Session, profile_id: uuid.UUID) -> BusinessProfile:
    profile = session.get(BusinessProfile, profile_id)
    if profile is None:
        raise NotFoundError("Profile not found")
    return profile


@router.get("/identities")
def list_identities(
    session: Db,
    dataset: str,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> IdentityPage:
    query = select(Identity).where(Identity.dataset_id == find_dataset(session, dataset).id)
    if cursor:
        query = query.where(Identity.id > cursor)
    rows = list(session.scalars(query.order_by(Identity.id).limit(limit + 1)))
    more = len(rows) > limit
    return IdentityPage(items=rows[:limit], next_cursor=rows[limit - 1].id if more else None)


@router.get("/identities/{identity_id}/permissions")
def get_permissions(
    session: Db, identity_id: uuid.UUID, at: AwareDatetime | None = None
) -> dict[str, Any]:
    """Quyền khai báo, quyền theo nghiệp vụ và thao tác đã quan sát, trả riêng từng phần."""
    identity, repository = find_identity(session, identity_id)
    moment = at or datetime.now(UTC)
    profile = profiles.effective_profile(session, identity.id, moment)
    return permission_report(repository, identity.id, profile, moment, NORMALIZER_VERSION)


@router.get("/identities/{identity_id}/profiles")
def list_profiles(session: Db, identity_id: uuid.UUID) -> list[ProfileOut]:
    find_identity(session, identity_id)
    return list(
        session.scalars(
            select(BusinessProfile)
            .where(BusinessProfile.identity_id == identity_id)
            .order_by(BusinessProfile.version.desc())
        )
    )


@router.post("/identities/{identity_id}/profiles", status_code=201)
def create_profile(session: Db, identity_id: uuid.UUID, body: profiles.ProfileInput) -> ProfileOut:
    identity, repository = find_identity(session, identity_id)
    profile = profiles.create_draft(repository, identity, body)
    session.commit()
    return profile


@router.post("/identities/{identity_id}/profiles/suggest", status_code=201)
def suggest_profile(session: Db, identity_id: uuid.UUID) -> ProfileOut:
    """Tạo bản nháp từ dữ liệu quan sát. Bản nháp không có hiệu lực cho tới khi được duyệt."""
    identity, repository = find_identity(session, identity_id)
    profile = profiles.suggest(repository, identity, NORMALIZER_VERSION)
    session.commit()
    return profile


async def _profile_file(request: Request) -> profiles.ProfileImport:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type not in FORMATS:
        raise InvalidInputError("Content-Type must be application/json or application/yaml")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > profiles.MAX_IMPORT_BYTES:
            raise InvalidInputError("Profile file is too large")
    return profiles.parse_profile(data, FORMATS[media_type])


@router.post("/profiles/import", status_code=201)
def import_profile(
    session: Db,
    dataset: str,
    data: Annotated[profiles.ProfileImport, Depends(_profile_file)],
) -> ProfileOut:
    repository = DatasetRepository(session, find_dataset(session, dataset).id)
    profile = profiles.import_profile(repository, data)
    session.commit()
    return profile


@router.get("/profiles/{profile_id}")
def get_profile(session: Db, profile_id: uuid.UUID) -> ProfileOut:
    return _profile(session, profile_id)


@router.put("/profiles/{profile_id}")
def update_profile(session: Db, profile_id: uuid.UUID, body: ProfileUpdate) -> ProfileOut:
    profile = profiles.update_draft(session, _profile(session, profile_id), body, body.revision)
    session.commit()
    return profile


@router.post("/profiles/{profile_id}/approve")
def approve_profile(
    session: Db, profile_id: uuid.UUID, body: ApproveInput, admin: Admin
) -> ProfileOut:
    profile = profiles.approve(
        session, _profile(session, profile_id), body.revision, admin, body.replace_current
    )
    session.commit()
    return profile


@router.post("/profiles/{profile_id}/retire")
def retire_profile(session: Db, profile_id: uuid.UUID) -> ProfileOut:
    profile = profiles.retire(session, _profile(session, profile_id))
    session.commit()
    return profile
