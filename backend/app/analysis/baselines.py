"""Vòng đời baseline: dựng từ một khoảng thời gian được chọn, duyệt, thay thế.

Baseline không bao giờ tự cập nhật. Nơi gọi quyết định commit.
"""

import uuid
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import Field, model_validator
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from app.analysis.behavior import (
    MODEL_VERSION,
    Observation,
    build_features,
    client_group,
    resource_group,
    source_group,
)
from app.analysis.profiles import lock_identity
from app.analysis.signal_store import SignalStore
from app.core.errors import ConflictError, InvalidInputError
from app.db.models import (
    BehavioralProfile,
    Coverage,
    Identity,
    NormalizedEvent,
    ProfileStatus,
    RawEvent,
    SignalResult,
)
from app.repository import DatasetRepository
from app.runtime_settings import baseline_params
from app.schemas import InputModel, UtcDatetime, no_nul, sha256_json

UNRESOLVED = "unresolved"  # phân nhóm của các sự kiện chưa rõ workload
BATCH_SIZE = 2000
MAX_LEARNING_DAYS = 180

FREQUENCY_RULE = "UnusualRequestFrequency"
NOVELTY_RULES = {
    "apis": "NewAPI",
    "resources": "NewResource",
    "sources": "NewSource",
    "clients": "NewClient",
}
ACCEPTABLE_RULES = Literal[
    "NewAPI", "NewResource", "NewSource", "NewClient", "UnusualRequestFrequency"
]
# Sự kiện khớp một trong các quy tắc này bị loại khỏi dữ liệu học, trừ khi được chấp nhận rõ ràng.
FLAG_RULES = (
    "ActionOutsideBusinessScope",
    "ResourceOutsideBusinessScope",
    "UnexpectedNetworkContext",
    "UnmappedWorkload",
    *NOVELTY_RULES.values(),
    FREQUENCY_RULE,
)


class GapInput(InputModel):
    start: UtcDatetime
    end: UtcDatetime

    @model_validator(mode="after")
    def is_ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class LearningInput(InputModel):
    """Khoảng học do người vận hành chọn."""

    window_start: UtcDatetime
    window_end: UtcDatetime
    # Xác nhận log của cả khoảng (trừ gaps) đầy đủ, để giờ trống được tính là không hoạt động.
    coverage_confirmed: bool = False
    gaps: list[GapInput] = Field(default=[], max_length=100)
    # Thay đổi hợp lệ: các sự kiện từng bị gắn tín hiệu nhưng được xác nhận là bình thường.
    accepted_event_ids: list[uuid.UUID] = Field(default=[], max_length=1000)
    accepted_rules: list[ACCEPTABLE_RULES] = Field(default=[], max_length=5)
    change_reason: Annotated[str, Field(max_length=2000)] = ""

    @model_validator(mode="after")
    def is_valid(self) -> Self:
        if self.window_end <= self.window_start:
            raise ValueError("window_end must be after window_start")
        if self.window_end - self.window_start > timedelta(days=MAX_LEARNING_DAYS):
            raise ValueError("the learning period is too long")
        no_nul(self.change_reason)
        if (self.accepted_event_ids or self.accepted_rules) and not self.change_reason.strip():
            raise ValueError("change_reason is required when accepting flagged events")
        return self


@dataclass(frozen=True)
class EventRow:
    id: uuid.UUID
    event_id: uuid.UUID
    identity_id: uuid.UUID
    identity_arn: str
    segment: str
    session_ref: str | None
    data_source: str
    resource: str | None
    iam_actions: tuple[str, ...]
    received_at: datetime
    source_ip: str | None
    user_agent: str | None
    object_key: str | None
    observation: Observation


def iter_events(
    session: Session, dataset_id: uuid.UUID, normalizer_version: str, *conditions: Any
) -> Iterator[list[EventRow]]:
    """Sự kiện có identity, theo thứ tự thời gian xảy ra. Mỗi lô là một truy vấn độc lập."""
    event = NormalizedEvent
    after = None
    while True:
        query = (
            select(
                event.id,
                RawEvent.event_id,
                event.identity_id,
                Identity.arn,
                event.workload_id,
                event.session_ref,
                event.iam_actions,
                RawEvent.source,
                event.occurred_at,
                event.received_at,
                event.event_source,
                event.event_name,
                event.outcome,
                event.bucket,
                event.object_key,
                event.resource_type,
                event.resource_name,
                event.source_ip_address,
                event.vpc_endpoint_id,
                event.user_agent,
            )
            .join(RawEvent, RawEvent.id == event.raw_event_id)
            .join(Identity, Identity.id == event.identity_id)
            .where(
                event.dataset_id == dataset_id,
                event.normalizer_version == normalizer_version,
                *conditions,
            )
            .order_by(event.occurred_at, event.id)
            .limit(BATCH_SIZE)
        )
        if after:
            query = query.where(tuple_(event.occurred_at, event.id) > after)
        rows = session.execute(query).all()
        if not rows:
            return
        yield [_event_row(row) for row in rows]
        after = (rows[-1].occurred_at, rows[-1].id)


def _event_row(row: Any) -> EventRow:
    named = f"{row.resource_type}:{row.resource_name}" if row.resource_name else None
    known_api = row.event_source and row.event_name
    return EventRow(
        row.id,
        row.event_id,
        row.identity_id,
        row.arn,
        str(row.workload_id) if row.workload_id else UNRESOLVED,
        row.session_ref,
        row.source,
        f"{row.bucket}/{row.object_key}" if row.bucket and row.object_key else named,
        tuple(item["action"] for item in row.iam_actions),
        row.received_at,
        row.source_ip_address,
        row.user_agent,
        row.object_key,
        Observation(
            row.occurred_at,
            f"{row.event_source}:{row.event_name}" if known_api else None,
            row.outcome,
            resource_group(row.bucket, row.object_key, named),
            source_group(row.source_ip_address, row.vpc_endpoint_id),
            client_group(row.user_agent),
        ),
    )


def _flagged(
    repository: DatasetRepository, identity_id: uuid.UUID
) -> tuple[dict[uuid.UUID, set[str]], set[tuple[str, str, datetime]]]:
    """Sự kiện và khung giờ (segment, api, giờ) đang có tín hiệu match."""
    store = SignalStore(repository.session, repository.dataset_id, {}, {})
    events: dict[uuid.UUID, set[str]] = {}
    windows = set()
    for by_rule in store.current(FLAG_RULES).values():
        for rule, signal in by_rule.items():
            if signal.identity_id != identity_id or signal.result is not SignalResult.MATCH:
                continue
            if rule == FREQUENCY_RULE:
                evidence = signal.evidence
                start = datetime.fromisoformat(evidence["window_start"])
                windows.add((evidence["baseline"]["segment"], evidence["api"], start))
            else:
                events.setdefault(signal.normalized_event_id, set()).add(rule)
    return events, windows


@dataclass
class _Training:
    segment: str
    observations: list[Observation]
    blocked: set[tuple[str, datetime]]
    excluded: Counter


def _collect(
    repository: DatasetRepository,
    identity: Identity,
    data: LearningInput,
    normalizer_version: str,
) -> dict[str, _Training]:
    event = NormalizedEvent
    accepted_rules, accepted_ids = set(data.accepted_rules), set(data.accepted_event_ids)
    flagged_events, flagged_windows = _flagged(repository, identity.id)
    if FREQUENCY_RULE in accepted_rules:
        flagged_windows = set()
    segments: dict[str, _Training] = {}
    batches = iter_events(
        repository.session,
        repository.dataset_id,
        normalizer_version,
        event.identity_id == identity.id,
        event.occurred_at >= data.window_start,
        event.occurred_at < data.window_end,
    )
    for row in (row for batch in batches for row in batch):
        training = segments.setdefault(row.segment, _Training(row.segment, [], set(), Counter()))
        item = row.observation
        rules = flagged_events.get(row.id, set()) - accepted_rules
        if row.event_id in accepted_ids:
            rules = set()
        elif (row.segment, item.api, item.window) in flagged_windows:
            rules = rules | {FREQUENCY_RULE}
        if any(gap.start <= item.occurred_at < gap.end for gap in data.gaps):
            rules = rules | {"gap"}
        if rules:
            training.excluded.update(rules)
            training.excluded["events"] += 1
            if item.api:
                training.blocked.add((item.api, item.window))
        else:
            training.observations.append(item)
    return segments


def _features(
    training: _Training, data: LearningInput, params: dict[str, Any]
) -> tuple[dict[str, Any], int, str]:
    features, count = build_features(
        training.observations,
        data.window_start,
        data.window_end,
        coverage_confirmed=data.coverage_confirmed,
        gaps=[(gap.start, gap.end) for gap in data.gaps],
        blocked=training.blocked,
        params=params,
    )
    return features, count, sha256_json({"features": features, "count": count})


def build(
    repository: DatasetRepository,
    identity: Identity,
    data: LearningInput,
    normalizer_version: str,
) -> list[BehavioralProfile]:
    """Dựng một bản nháp cho mỗi workload có sự kiện trong khoảng học.

    Nơi gọi phải chạy phân tích trước để các sự kiện cần loại đã có tín hiệu.
    """
    if data.window_end > datetime.now(UTC):
        raise InvalidInputError("The learning period must be in the past")
    session = repository.session
    lock_identity(session, identity.id)
    segments = _collect(repository, identity, data, normalizer_version)
    if not segments:
        raise ConflictError("No events for this identity in the learning period")
    params = baseline_params(session)
    created = []
    for segment, training in sorted(segments.items()):
        features, count, digest = _features(training, data, params)
        latest = session.scalar(
            select(func.max(BehavioralProfile.version)).where(
                BehavioralProfile.identity_id == identity.id, BehavioralProfile.segment == segment
            )
        )
        created.append(
            repository.add(
                BehavioralProfile(
                    identity_id=identity.id,
                    segment=segment,
                    workload_id=None if segment == UNRESOLVED else uuid.UUID(segment),
                    version=(latest or 0) + 1,
                    model_version=MODEL_VERSION,
                    params=params,
                    window_start=data.window_start,
                    window_end=data.window_end,
                    sample_count=count,
                    coverage=Coverage.COMPLETE if data.coverage_confirmed else Coverage.UNKNOWN,
                    features=features,
                    learning_input=data.model_dump(mode="json"),
                    excluded=dict(training.excluded),
                    content_digest=digest,
                )
            )
        )
    return created


def approve(
    repository: DatasetRepository,
    baseline: BehavioralProfile,
    approver_ref: str,
    normalizer_version: str,
    effective_from: datetime | None = None,
    replace_current: bool = False,
) -> BehavioralProfile:
    """Xác nhận khoảng học phù hợp. Dựng lại để chắc dữ liệu chưa đổi kể từ lúc xem."""
    session = repository.session
    lock_identity(session, baseline.identity_id)
    session.refresh(baseline)
    if baseline.status is not ProfileStatus.DRAFT:
        raise ConflictError("Only a draft baseline can be approved")
    if baseline.model_version != MODEL_VERSION:
        raise ConflictError("The baseline was built by another model version. Rebuild it")
    if all(item["reason"] for item in baseline.features["sufficiency"].values()):
        raise ConflictError("The learning period has too little data")
    data = LearningInput.model_validate(baseline.learning_input)
    identity = repository.get(Identity, baseline.identity_id)
    training = _collect(repository, identity, data, normalizer_version).get(baseline.segment)
    if training is None or _features(training, data, baseline.params)[2] != baseline.content_digest:
        raise ConflictError("Events in the learning period changed. Rebuild the baseline")

    start = effective_from or baseline.window_end
    if start < baseline.window_end:
        raise ConflictError("effective_from must not be inside the learning period")
    for other in _approved(session, baseline, start):
        if not replace_current or other.effective_from > start:
            raise ConflictError("Another approved baseline covers this period")
        other.status, other.effective_to = ProfileStatus.RETIRED, start
    session.flush()
    baseline.status, baseline.effective_from = ProfileStatus.APPROVED, start
    baseline.approver_ref, baseline.approved_at = approver_ref, datetime.now(UTC)
    session.flush()
    return baseline


def _approved(
    session: Session, baseline: BehavioralProfile, start: datetime
) -> Iterable[BehavioralProfile]:
    other = BehavioralProfile
    return session.scalars(
        select(other).where(
            other.identity_id == baseline.identity_id,
            other.segment == baseline.segment,
            other.status != ProfileStatus.DRAFT,
            or_(other.effective_to.is_(None), other.effective_to > start),
            or_(other.effective_to.is_(None), other.effective_to > other.effective_from),
        )
    ).all()


def retire(session: Session, baseline: BehavioralProfile) -> BehavioralProfile:
    lock_identity(session, baseline.identity_id)
    session.refresh(baseline)
    if baseline.status is not ProfileStatus.APPROVED:
        raise ConflictError("Only an approved baseline can be retired")
    baseline.effective_to = max(datetime.now(UTC), baseline.effective_from)
    baseline.status = ProfileStatus.RETIRED
    session.flush()
    return baseline
