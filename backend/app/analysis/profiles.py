"""Quản lý hồ sơ nghiệp vụ: nhập, sửa, duyệt, thu hồi và gợi ý.

Chỉ hàm approve chuyển bản nháp thành phạm vi được xác nhận. Nơi gọi quyết định commit.
"""

import ipaddress
import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import AfterValidator, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.analysis.permissions import load_policies
from app.analysis.policy import BUCKET_ACTIONS, SUPPORTED_ACTIONS, declared_grants
from app.analysis.scope import Scope
from app.core.errors import ConflictError, InvalidInputError
from app.db.models import (
    BusinessProfile,
    EventOutcome,
    Identity,
    NormalizedEvent,
    ProfileOrigin,
    ProfileScope,
    ProfileStatus,
    Workload,
    WorkloadSnapshot,
)
from app.repository import DatasetRepository
from app.schemas import InputModel, RoleArn, UtcDatetime, no_nul

MAX_IMPORT_BYTES = 256 * 1024
MAX_SUGGESTED_SCOPES = 200

Action = Literal[SUPPORTED_ACTIONS]
Text = Annotated[str, AfterValidator(no_nul)]
WorkloadArn = Annotated[
    str,
    StringConstraints(
        pattern=r"^arn:aws[a-z-]*:ec2:[a-z0-9-]+:[0-9]{12}:instance/i-[0-9a-f]{8,17}\z"
    ),
]
BucketName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]\z")]
VpcEndpointId = Annotated[str, StringConstraints(pattern=r"^vpce-[0-9a-f]{8,17}\z")]


def _cidr(value: str) -> str:
    return str(ipaddress.ip_network(value))  # báo lỗi khi còn bit host, tránh hiểu nhầm phạm vi


class ScopeInput(InputModel):
    """Một tổ hợp được phép. Các dòng không được ghép chéo với nhau."""

    action: Action
    bucket: BucketName
    prefix: Text = Field(default="", max_length=1024)
    workload_arn: WorkloadArn | None = None
    utc_hour_start: int | None = Field(default=None, ge=0, le=23)
    utc_hour_end: int | None = Field(default=None, ge=1, le=24)

    @model_validator(mode="after")
    def combination_is_valid(self) -> Self:
        if (self.utc_hour_start is None) != (self.utc_hour_end is None):
            raise ValueError("utc_hour_start and utc_hour_end must be given together")
        if self.utc_hour_start is not None and self.utc_hour_start == self.utc_hour_end:
            raise ValueError("the hour range is empty")
        if self.action in BUCKET_ACTIONS and self.prefix:
            raise ValueError("prefix is not supported for bucket actions")
        return self


class ProfileInput(InputModel):
    purpose: Text = Field(default="", max_length=4000)
    scopes: list[ScopeInput] = Field(default=[], max_length=500)
    expected_workloads: list[WorkloadArn] = Field(default=[], max_length=500)
    approved_cidrs: list[Annotated[str, AfterValidator(_cidr)]] = Field(default=[], max_length=100)
    approved_vpc_endpoints: list[VpcEndpointId] = Field(default=[], max_length=100)
    # Mẫu có * và ?. Chỉ để tham khảo, không tạo tín hiệu.
    expected_user_agents: list[Annotated[Text, Field(min_length=1, max_length=512)]] = Field(
        default=[], max_length=50
    )
    valid_from: UtcDatetime | None = None
    valid_to: UtcDatetime | None = None

    @model_validator(mode="after")
    def references_are_consistent(self) -> Self:
        if self.valid_to and self.valid_from and self.valid_to <= self.valid_from:
            raise ValueError("valid_to must be after valid_from")
        named = {scope.workload_arn for scope in self.scopes if scope.workload_arn}
        if not named <= set(self.expected_workloads):
            raise ValueError("a scope uses a workload that is not in expected_workloads")
        return self


class ProfileImport(ProfileInput):
    identity_arn: RoleArn
    # Chỉ cần khi role từng bị xóa rồi tạo lại cùng ARN.
    aws_unique_id: Annotated[str, StringConstraints(pattern=r"^AROA[A-Z0-9]{1,124}\z")] | None = (
        None
    )


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader không nhận alias (chống phình dữ liệu) và không nhận khóa lặp."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            raise yaml.YAMLError("aliases are not allowed")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        if len(keys) != len({str(key) for key in keys}):
            raise yaml.YAMLError("duplicate key")
        return super().construct_mapping(node, deep)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def parse_profile(data: bytes, file_format: Literal["yaml", "json"]) -> ProfileImport:
    if len(data) > MAX_IMPORT_BYTES:
        raise InvalidInputError("Profile file is too large")
    try:
        text = data.decode("utf-8-sig")
        if file_format == "json":
            content = json.loads(text, object_pairs_hook=_unique_object)
        else:
            content = yaml.load(text, Loader=_StrictLoader)  # noqa: S506 (kế thừa SafeLoader)
    except (ValueError, TypeError, yaml.YAMLError, RecursionError):
        raise InvalidInputError(f"Profile file is not valid {file_format.upper()}") from None
    try:
        return ProfileImport.model_validate(content)
    except ValidationError as error:
        fields = sorted({".".join(map(str, item["loc"])) or "profile" for item in error.errors()})
        raise InvalidInputError(f"Invalid profile fields: {', '.join(fields[:10])}") from None


# Vòng đời


def _apply(profile: BusinessProfile, data: ProfileInput) -> None:
    for name in (
        "purpose", "expected_workloads", "approved_cidrs", "approved_vpc_endpoints",
        "expected_user_agents", "valid_from", "valid_to",
    ):  # fmt: skip
        setattr(profile, name, getattr(data, name))
    profile.scopes = [
        ProfileScope(position=index, **scope.model_dump())
        for index, scope in enumerate(data.scopes)
    ]


def lock_identity(session: Session, identity_id: uuid.UUID) -> None:
    """Xếp hàng các thay đổi hồ sơ của cùng một identity."""
    session.execute(select(Identity.id).where(Identity.id == identity_id).with_for_update())


def create_draft(
    repository: DatasetRepository,
    identity: Identity,
    data: ProfileInput,
    origin: ProfileOrigin = ProfileOrigin.DECLARED,
    basis: dict[str, Any] | None = None,
) -> BusinessProfile:
    lock_identity(repository.session, identity.id)
    latest = repository.session.scalar(
        select(func.max(BusinessProfile.version)).where(BusinessProfile.identity_id == identity.id)
    )
    profile = BusinessProfile(
        identity_id=identity.id,
        version=(latest or 0) + 1,
        origin=origin,
        suggestion_basis=basis or {},
    )
    _apply(profile, data)
    return repository.add(profile)


def import_profile(repository: DatasetRepository, data: ProfileImport) -> BusinessProfile:
    """Tạo bản nháp từ tệp. File không thể tự khai trạng thái đã duyệt."""
    identities = repository.find_identities(data.identity_arn, data.aws_unique_id)
    if not identities:
        raise InvalidInputError("Identity is not in this dataset. Collect inventory first")
    if len(identities) > 1:
        raise InvalidInputError("Several roles used this ARN. Set aws_unique_id")
    draft = ProfileInput.model_validate(data.model_dump(exclude={"identity_arn", "aws_unique_id"}))
    return create_draft(repository, identities[0], draft)


def _editable(session: Session, profile: BusinessProfile, revision: int) -> None:
    lock_identity(session, profile.identity_id)
    session.refresh(profile)
    if profile.status is not ProfileStatus.DRAFT:
        raise ConflictError("Only a draft can be changed. Create a new version instead")
    if profile.revision != revision:
        raise ConflictError("The profile was changed by someone else. Reload it")


def update_draft(
    session: Session, profile: BusinessProfile, data: ProfileInput, revision: int
) -> BusinessProfile:
    _editable(session, profile, revision)
    _apply(profile, data)
    profile.revision += 1
    session.flush()
    return profile


def approve(
    session: Session,
    profile: BusinessProfile,
    revision: int,
    approver_ref: str,
    replace_current: bool = False,
) -> BusinessProfile:
    """Xác nhận đúng nội dung ở revision đã xem. replace_current kết thúc hồ sơ đang hiệu lực."""
    _editable(session, profile, revision)
    if not profile.purpose.strip() or not profile.scopes:
        raise ConflictError("A purpose and at least one scope are required before approval")
    now = datetime.now(UTC)
    start = profile.valid_from or now
    if profile.valid_to and profile.valid_to <= start:
        raise ConflictError("The profile would already be expired")
    for other in _overlapping(session, profile, start):
        if not replace_current or other.valid_from > start:
            raise ConflictError("Another approved profile covers this period")
        other.status, other.valid_to = ProfileStatus.RETIRED, start
    session.flush()
    profile.valid_from = start
    profile.status = ProfileStatus.APPROVED
    profile.approver_ref, profile.approved_at = approver_ref, now
    session.flush()
    return profile


def _overlapping(session: Session, profile: BusinessProfile, start: datetime):
    query = select(BusinessProfile).where(
        BusinessProfile.identity_id == profile.identity_id,
        BusinessProfile.status != ProfileStatus.DRAFT,
        or_(BusinessProfile.valid_to.is_(None), BusinessProfile.valid_to > start),
        or_(
            BusinessProfile.valid_to.is_(None),
            BusinessProfile.valid_to > BusinessProfile.valid_from,
        ),
    )
    if profile.valid_to:
        query = query.where(BusinessProfile.valid_from < profile.valid_to)
    return list(session.scalars(query))


def retire(session: Session, profile: BusinessProfile) -> BusinessProfile:
    """Kết thúc hiệu lực từ bây giờ. Hồ sơ vẫn dùng để xét các sự kiện trước đó."""
    lock_identity(session, profile.identity_id)
    session.refresh(profile)
    if profile.status is not ProfileStatus.APPROVED:
        raise ConflictError("Only an approved profile can be retired")
    end = max(datetime.now(UTC), profile.valid_from)
    profile.valid_to = min(profile.valid_to, end) if profile.valid_to else end
    profile.status = ProfileStatus.RETIRED
    session.flush()
    return profile


def effective_at(at: datetime) -> tuple:
    """Điều kiện SQL cho hồ sơ đã duyệt có hiệu lực tại `at`."""
    return (
        BusinessProfile.status != ProfileStatus.DRAFT,
        BusinessProfile.valid_from <= at,
        or_(BusinessProfile.valid_to.is_(None), BusinessProfile.valid_to > at),
    )


def effective_profile(
    session: Session, identity_id: uuid.UUID, at: datetime
) -> BusinessProfile | None:
    """Hồ sơ đã được duyệt có hiệu lực tại `at`. Bản nháp và gợi ý không bao giờ được trả."""
    return session.scalar(
        select(BusinessProfile).where(BusinessProfile.identity_id == identity_id, *effective_at(at))
    )


def is_effective(profile: BusinessProfile, at: datetime) -> bool:
    """Cùng điều kiện với effective_profile, dùng khi hồ sơ đã được nạp sẵn."""
    return (
        profile.status is not ProfileStatus.DRAFT
        and profile.valid_from <= at
        and (profile.valid_to is None or at < profile.valid_to)
    )


def profile_scopes(profile: BusinessProfile) -> list[Scope]:
    return [
        Scope(s.action, s.bucket, s.prefix, s.workload_arn, s.utc_hour_start, s.utc_hour_end)
        for s in profile.scopes
    ]


# Gợi ý


def suggest(
    repository: DatasetRepository, identity: Identity, normalizer_version: str
) -> BusinessProfile:
    """Tạo bản nháp từ dữ liệu quan sát. purpose để trống nên không thể duyệt mà không xem lại."""
    session = repository.session
    events = session.execute(
        select(
            NormalizedEvent.iam_actions,
            NormalizedEvent.vpc_endpoint_id,
            NormalizedEvent.occurred_at,
        ).where(
            NormalizedEvent.dataset_id == repository.dataset_id,
            NormalizedEvent.identity_id == identity.id,
            NormalizedEvent.normalizer_version == normalizer_version,
            NormalizedEvent.outcome == EventOutcome.SUCCEEDED,
        )
    ).all()
    found: Counter[tuple[str, str, str]] = Counter()
    endpoints, times = set(), []
    for actions, endpoint, occurred_at in events:
        keys = {
            key for item in actions if (key := _scope_key(item["action"], item["resource_arn"]))
        }
        if not keys:
            continue
        found.update(keys)
        times.append(occurred_at)
        if endpoint:
            endpoints.add(endpoint)
    sources = {key: {"source": "observed_events", "events": n} for key, n in found.items()}

    declared, _ = declared_grants(
        load_policies(repository, identity.id, datetime.now(UTC)).policies
    )
    skipped = 0
    for grant in declared:
        head = grant.resource.removesuffix("*")
        key = _scope_key(grant.action, head) if "${" not in head and "*" not in head else None
        if key is None or not grant.certain:
            skipped += 1
        else:
            sources.setdefault(key, {"source": "declared_policy", "events": 0})
    if not sources:
        raise ConflictError("Not enough data to suggest a profile")

    scopes, kept = [], []
    for key in sorted(sources, key=lambda item: (-sources[item]["events"], item)):
        try:
            scope = ScopeInput(action=key[0], bucket=key[1], prefix=key[2])
        except ValidationError:
            continue
        if len(scopes) < MAX_SUGGESTED_SCOPES:
            scopes.append(scope)
            kept.append(
                {**scope.model_dump(include={"action", "bucket", "prefix"}), **sources[key]}
            )
    workloads = _latest_workloads(repository, identity.id)
    basis = {
        "scopes": kept,
        "observed_from": min(times).isoformat() if times else None,
        "observed_to": max(times).isoformat() if times else None,
        "omitted_scopes": len(sources) - len(kept),
        "broad_or_uncertain_grants_skipped": skipped,
        "workloads_from": "latest_inventory",
        "warning": "Dữ liệu quan sát có thể chứa hành vi lạm dụng. Cần xem lại trước khi duyệt.",
    }
    valid_endpoints = sorted(e for e in endpoints if e.startswith("vpce-"))
    try:
        data = ProfileInput(
            scopes=scopes, expected_workloads=workloads, approved_vpc_endpoints=valid_endpoints
        )
    except ValidationError:
        data = ProfileInput(scopes=scopes, expected_workloads=workloads)
    return create_draft(repository, identity, data, ProfileOrigin.SUGGESTED, basis)


def _scope_key(action: str, resource_arn: str | None) -> tuple[str, str, str] | None:
    if action not in SUPPORTED_ACTIONS or not resource_arn or ":::" not in resource_arn:
        return None
    bucket, slash, key = resource_arn.split(":::", 1)[1].partition("/")
    if action in BUCKET_ACTIONS:
        return (action, bucket, "") if bucket and not slash else None
    if not slash:
        return None
    folder, separator, _ = key.rpartition("/")
    return action, bucket, folder + separator


def _latest_workloads(repository: DatasetRepository, identity_id: uuid.UUID) -> list[str]:
    snapshot = WorkloadSnapshot
    latest = (
        select(snapshot.collection_job_id)
        .where(snapshot.dataset_id == repository.dataset_id)
        .order_by(snapshot.observed_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    return list(
        repository.session.scalars(
            select(Workload.arn)
            .join(snapshot, snapshot.workload_id == Workload.id)
            .where(snapshot.identity_id == identity_id, snapshot.collection_job_id == latest)
            .order_by(Workload.arn)
            .limit(500)
        )
    )
