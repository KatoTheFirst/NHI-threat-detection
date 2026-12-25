"""API cho identity, quyền và hồ sơ nghiệp vụ. Mọi đường dẫn đều cần quyền quản trị."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis import profiles
from app.analysis.permissions import permission_report
from app.analysis.signal_store import LINKED_ROLE_PATH
from app.api.auth import Admin, require_admin
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import InvalidInputError, NotFoundError
from app.db.models import (
    Alert,
    AlertPriority,
    AlertStatus,
    BehavioralProfile,
    BusinessProfile,
    Classification,
    Dataset,
    Identity,
    NormalizedEvent,
    ProfileOrigin,
    ProfileStatus,
    WorkloadSnapshot,
)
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


class IdentityRow(IdentityOut):
    identity_type: str = "IAM role"  # MVP chỉ theo dõi role
    service_linked: bool
    workloads: int
    open_alerts: int
    highest_priority: AlertPriority | None
    has_profile: bool
    has_draft_profile: bool
    has_baseline: bool
    last_event_at: datetime | None


class IdentityPage(BaseModel):
    items: list[IdentityRow]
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
    q: Annotated[str | None, Query(max_length=200)] = None,
    has_open_alerts: bool | None = None,
    has_profile: bool | None = None,
    include_service_linked: bool = True,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> IdentityPage:
    now = datetime.now(UTC)
    query = select(Identity).where(Identity.dataset_id == find_dataset(session, dataset).id)
    if q:
        query = query.where(Identity.arn.icontains(q, autoescape=True))
    if not include_service_linked:
        query = query.where(~Identity.arn.contains(LINKED_ROLE_PATH, autoescape=True))
    open_alert = _open_alerts().where(Alert.identity_id == Identity.id).exists()
    profile = (
        select(BusinessProfile.id)
        .where(BusinessProfile.identity_id == Identity.id, *profiles.effective_at(now))
        .exists()
    )
    if has_open_alerts is not None:
        query = query.where(open_alert if has_open_alerts else ~open_alert)
    if has_profile is not None:
        query = query.where(profile if has_profile else ~profile)
    if cursor:
        query = query.where(Identity.id > cursor)
    rows = list(session.scalars(query.order_by(Identity.id).limit(limit + 1)))
    more = len(rows) > limit
    return IdentityPage(
        items=_identity_rows(session, rows[:limit], now),
        next_cursor=rows[limit - 1].id if more else None,
    )


def _open_alerts():
    """Cảnh báo cần xem. Thiếu dữ liệu không được tính là cảnh báo về danh tính."""
    return select(Alert.identity_id, Alert.priority).where(
        Alert.is_current,
        Alert.status != AlertStatus.CLOSED,
        Alert.classification != Classification.INSUFFICIENT_EVIDENCE,
    )


def _identity_rows(session: Session, rows: list[Identity], now: datetime) -> list[IdentityRow]:
    ids = [row.id for row in rows]
    snapshot, baseline, event = WorkloadSnapshot, BehavioralProfile, NormalizedEvent
    if not ids:
        return []
    latest = (
        select(snapshot.collection_job_id)
        .where(snapshot.dataset_id == rows[0].dataset_id)
        .order_by(snapshot.observed_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    workloads = dict(
        session.execute(
            select(snapshot.identity_id, func.count())
            .where(snapshot.identity_id.in_(ids), snapshot.collection_job_id == latest)
            .group_by(snapshot.identity_id)
        ).all()
    )
    alerts: dict[uuid.UUID, list[AlertPriority]] = {}
    for identity_id, priority in session.execute(_open_alerts().where(Alert.identity_id.in_(ids))):
        alerts.setdefault(identity_id, []).append(priority)
    approved = set(
        session.scalars(
            select(BusinessProfile.identity_id).where(
                BusinessProfile.identity_id.in_(ids), *profiles.effective_at(now)
            )
        )
    )
    drafts = set(
        session.scalars(
            select(BusinessProfile.identity_id).where(
                BusinessProfile.identity_id.in_(ids), BusinessProfile.status == ProfileStatus.DRAFT
            )
        )
    )
    learned = set(
        session.scalars(
            select(baseline.identity_id).where(
                baseline.identity_id.in_(ids), baseline.status == ProfileStatus.APPROVED
            )
        )
    )
    last = dict(
        session.execute(
            select(event.identity_id, func.max(event.occurred_at))
            .where(event.identity_id.in_(ids))
            .group_by(event.identity_id)
        ).all()
    )
    return [
        IdentityRow(
            **IdentityOut.model_validate(row).model_dump(),
            service_linked=LINKED_ROLE_PATH in row.arn,
            workloads=workloads.get(row.id, 0),
            open_alerts=len(alerts.get(row.id, [])),
            highest_priority=min(
                alerts.get(row.id, []), key=list(AlertPriority).index, default=None
            ),
            has_profile=row.id in approved,
            has_draft_profile=row.id in drafts,
            has_baseline=row.id in learned,
            last_event_at=last.get(row.id),
        )
        for row in rows
    ]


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
