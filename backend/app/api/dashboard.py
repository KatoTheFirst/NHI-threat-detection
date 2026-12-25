"""API đọc cho dashboard: dataset, tổng quan, sự kiện, hành vi, thu thập và cài đặt."""

import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import Date, cast, func, select, tuple_
from sqlalchemy.orm import Session

from app import runtime_settings
from app.analysis.baselines import UNRESOLVED, iter_events
from app.analysis.behavior import FEATURES, build_features
from app.analysis.signal_store import LINKED_ROLE_PATH
from app.api.auth import Admin, require_admin
from app.api.baselines import BaselineSummary
from app.api.detection import Limit
from app.api.profiles import Db, OutputModel, find_dataset, find_identity
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.config import Settings
from app.core.errors import InvalidInputError, NotFoundError
from app.core.validation import config_problems
from app.db.models import (
    Alert,
    AlertPriority,
    AlertStatus,
    BehavioralProfile,
    Classification,
    CollectionCheckpoint,
    CollectionJob,
    Dataset,
    DataStatus,
    EventOutcome,
    Identity,
    JobStatus,
    NormalizedEvent,
    ProfileStatus,
    RawEvent,
    WorkerStatus,
    Workload,
    WorkloadSnapshot,
)
from app.detection.engine import event_view
from app.detection.runs import is_pending, last_run
from app.repository import DatasetRepository
from app.worker import is_alive

router = APIRouter(tags=["dashboard"], dependencies=[Depends(require_admin)])

AWS_SOURCES = ("aws_inventory", "cloudtrail_s3")
MAX_VALUES = 50


def dataset_mode(session: Session, dataset: Dataset) -> str:
    """Nguồn của dữ liệu. aws_live chỉ nói dữ liệu đến từ AWS, không nói đã được đối chiếu."""
    if dataset.data_status is not DataStatus.UNKNOWN:
        return dataset.data_status.value
    live = session.scalar(
        select(CollectionJob.id)
        .where(CollectionJob.dataset_id == dataset.id, CollectionJob.source.in_(AWS_SOURCES))
        .limit(1)
    )
    return "aws_live" if live else "imported"


class DatasetOut(BaseModel):
    name: str
    mode: str
    data_status: DataStatus
    created_at: datetime


def _dataset_out(session: Session, dataset: Dataset) -> DatasetOut:
    return DatasetOut(
        name=dataset.name,
        mode=dataset_mode(session, dataset),
        data_status=dataset.data_status,
        created_at=dataset.created_at,
    )


@router.get("/datasets")
def list_datasets(session: Db) -> list[DatasetOut]:
    rows = session.scalars(select(Dataset).order_by(Dataset.created_at.desc()).limit(200))
    return [_dataset_out(session, row) for row in rows]


class JobOut(OutputModel):
    id: uuid.UUID
    source: str
    status: JobStatus
    coverage: str
    error_code: str | None
    started_at: datetime | None
    finished_at: datetime | None
    received_count: int
    inserted_count: int
    duplicate_count: int
    conflict_count: int
    rejected_count: int
    details: dict[str, Any]


class CheckpointOut(OutputModel):
    prefix: str
    resume_date: date
    updated_at: datetime


class WorkerOut(BaseModel):
    name: str
    alive: bool
    state: str
    detail: str | None
    beat_at: datetime


class RunOut(OutputModel):
    trigger: str
    status: JobStatus
    error_code: str | None
    started_at: datetime
    finished_at: datetime | None


class ProcessingOut(BaseModel):
    workers: list[WorkerOut]
    last_run: RunOut | None
    # Có dữ liệu mới mà Detection Engine chưa xử lý.
    pending: bool


class CollectionOut(BaseModel):
    app_mode: str
    processing: ProcessingOut
    aws_enabled_in_env: bool
    aws_active: bool
    # Có từng đọc AWS thành công cho dataset này hay chưa.
    aws_connected_at: datetime | None
    jobs: list[JobOut]
    checkpoints: list[CheckpointOut]


def _collection(session: Session, settings: Settings, dataset: Dataset, limit: int):
    job = CollectionJob
    jobs = session.scalars(
        select(job)
        .where(job.dataset_id == dataset.id)
        .order_by(job.created_at.desc(), job.id)
        .limit(limit)
    )
    connected = session.scalar(
        select(func.max(job.finished_at)).where(
            job.dataset_id == dataset.id,
            job.source.in_(AWS_SOURCES),
            job.status.in_([JobStatus.SUCCEEDED, JobStatus.PARTIAL]),
        )
    )
    checkpoints = session.scalars(
        select(CollectionCheckpoint)
        .where(CollectionCheckpoint.dataset_id == dataset.id)
        .order_by(CollectionCheckpoint.prefix)
    )
    run = last_run(session, dataset.id)
    workers = session.scalars(select(WorkerStatus).order_by(WorkerStatus.name))
    return CollectionOut(
        app_mode=settings.app_mode,
        processing=ProcessingOut(
            workers=[
                WorkerOut(
                    name=row.name,
                    alive=is_alive(session, row.name),
                    state=row.state,
                    detail=row.detail,
                    beat_at=row.beat_at,
                )
                for row in workers
            ],
            last_run=RunOut.model_validate(run) if run else None,
            pending=is_pending(session, dataset.id),
        ),
        aws_enabled_in_env=settings.app_mode == "live" and settings.aws_collection_enabled,
        aws_active=runtime_settings.aws_allowed(session, settings),
        aws_connected_at=connected,
        jobs=[JobOut.model_validate(row) for row in jobs],
        checkpoints=[CheckpointOut.model_validate(row) for row in checkpoints],
    )


@router.get("/collection")
def get_collection(session: Db, request: Request, dataset: str, limit: Limit = 20) -> CollectionOut:
    found = find_dataset(session, dataset)
    return _collection(session, request.app.state.settings, found, limit)


class DayCount(BaseModel):
    day: date
    succeeded: int = 0
    denied: int = 0
    failed: int = 0
    unknown: int = 0


class IdentityAlerts(BaseModel):
    identity_id: uuid.UUID
    name: str
    arn: str
    open_alerts: int
    highest_priority: AlertPriority


class Overview(BaseModel):
    dataset: DatasetOut
    identities: int
    service_linked_identities: int
    workloads: int
    workloads_linked: int
    events: int
    last_event_at: datetime | None
    last_updated_at: datetime | None
    alerts_by_status: dict[str, int]
    open_alerts_by_class: dict[str, int]
    open_alerts_by_priority: dict[str, int]
    # Các ngày UTC liên tiếp, kết thúc ở ngày có sự kiện mới nhất.
    event_days: list[DayCount]
    identities_with_alerts: list[IdentityAlerts]
    collection: CollectionOut


def _latest_inventory(dataset_id: uuid.UUID):
    snapshot = WorkloadSnapshot
    return (
        select(snapshot.collection_job_id)
        .where(snapshot.dataset_id == dataset_id)
        .order_by(snapshot.observed_at.desc())
        .limit(1)
        .scalar_subquery()
    )


def _event_days(session: Session, dataset_id: uuid.UUID, last: datetime | None, days: int):
    if last is None:
        return []
    event = NormalizedEvent
    first_day = last.date() - timedelta(days=days - 1)
    result = {
        first_day + timedelta(days=n): DayCount(day=first_day + timedelta(days=n))
        for n in range(days)
    }
    day = cast(event.occurred_at, Date)  # kết nối luôn dùng múi giờ UTC
    rows = session.execute(
        select(day, event.outcome, func.count())
        .where(
            event.dataset_id == dataset_id,
            event.normalizer_version == NORMALIZER_VERSION,
            day >= first_day,
        )
        .group_by(day, event.outcome)
    )
    for moment, outcome, count in rows:
        setattr(result[moment], outcome.value, count)
    return list(result.values())


@router.get("/overview")
def get_overview(
    session: Db,
    request: Request,
    dataset: str,
    days: Annotated[int, Query(ge=7, le=90)] = 30,
) -> Overview:
    found = find_dataset(session, dataset)
    key = found.id
    linked = Identity.arn.contains(LINKED_ROLE_PATH, autoescape=True)
    total, service = session.execute(
        select(func.count(), func.count().filter(linked)).where(Identity.dataset_id == key)
    ).one()
    workloads = session.scalar(
        select(func.count()).select_from(Workload).where(Workload.dataset_id == key)
    )
    workloads_linked = session.scalar(
        select(func.count(WorkloadSnapshot.workload_id.distinct())).where(
            WorkloadSnapshot.dataset_id == key,
            WorkloadSnapshot.collection_job_id == _latest_inventory(key),
            WorkloadSnapshot.identity_id.is_not(None),
        )
    )
    events, last_event, last_received = session.execute(
        select(func.count(), func.max(RawEvent.occurred_at), func.max(RawEvent.received_at)).where(
            RawEvent.dataset_id == key
        )
    ).one()
    last_job = session.scalar(
        select(func.max(CollectionJob.finished_at)).where(CollectionJob.dataset_id == key)
    )
    alerts = session.execute(
        select(Alert.status, Alert.classification, Alert.priority, Alert.identity_id, func.count())
        .where(Alert.dataset_id == key, Alert.is_current)
        .group_by(Alert.status, Alert.classification, Alert.priority, Alert.identity_id)
    ).all()
    by_status: Counter[str] = Counter({status.value: 0 for status in AlertStatus})
    by_class: Counter[str] = Counter({kind.value: 0 for kind in Classification})
    by_priority: Counter[str] = Counter({level.value: 0 for level in AlertPriority})
    per_identity: dict[uuid.UUID, list[tuple[AlertPriority, int]]] = {}
    for status, kind, priority, identity_id, count in alerts:
        by_status[status.value] += count
        if status is AlertStatus.CLOSED:
            continue
        by_class[kind.value] += count
        by_priority[priority.value] += count
        if identity_id and kind is not Classification.INSUFFICIENT_EVIDENCE:
            per_identity.setdefault(identity_id, []).append((priority, count))
    order = list(AlertPriority)
    names = {
        row.id: row
        for row in session.scalars(select(Identity).where(Identity.id.in_(list(per_identity))))
    }
    flagged = [
        IdentityAlerts(
            identity_id=identity_id,
            name=names[identity_id].name,
            arn=names[identity_id].arn,
            open_alerts=sum(count for _, count in items),
            highest_priority=min((level for level, _ in items), key=order.index),
        )
        for identity_id, items in per_identity.items()
    ]
    flagged.sort(key=lambda row: (order.index(row.highest_priority), -row.open_alerts, row.name))
    return Overview(
        dataset=_dataset_out(session, found),
        identities=total - service,
        service_linked_identities=service,
        workloads=workloads,
        workloads_linked=workloads_linked,
        events=events,
        last_event_at=last_event,
        last_updated_at=max(filter(None, (last_received, last_job)), default=None),
        alerts_by_status=dict(by_status),
        open_alerts_by_class=dict(by_class),
        open_alerts_by_priority=dict(by_priority),
        event_days=_event_days(session, key, last_event, days),
        identities_with_alerts=flagged[:10],
        collection=_collection(session, request.app.state.settings, found, 5),
    )


class EventList(BaseModel):
    items: list[dict[str, Any]]
    next_cursor: uuid.UUID | None


@router.get("/events")
def list_events(
    session: Db,
    dataset: str,
    identity_id: uuid.UUID | None = None,
    outcome: EventOutcome | None = None,
    cursor: uuid.UUID | None = None,
    limit: Limit = 25,
) -> EventList:
    event = NormalizedEvent
    query = (
        select(event, RawEvent)
        .join(RawEvent, RawEvent.id == event.raw_event_id)
        .where(
            event.dataset_id == find_dataset(session, dataset).id,
            event.normalizer_version == NORMALIZER_VERSION,
        )
    )
    if identity_id:
        query = query.where(event.identity_id == identity_id)
    if outcome:
        query = query.where(event.outcome == outcome)
    if cursor:
        last = session.execute(
            select(event.occurred_at, event.id).where(event.id == cursor)
        ).first()
        if last is None:
            raise InvalidInputError("Unknown cursor")
        query = query.where(tuple_(event.occurred_at, event.id) < tuple(last))
    rows = session.execute(
        query.order_by(event.occurred_at.desc(), event.id.desc()).limit(limit + 1)
    ).all()
    more = len(rows) > limit
    return EventList(
        items=[event_view(item, raw) for item, raw in rows[:limit]],
        next_cursor=rows[limit - 1][0].id if more else None,
    )


@router.get("/events/{event_id}")
def get_event(session: Db, event_id: uuid.UUID, dataset: str) -> dict[str, Any]:
    """Bản ghi CloudTrail như đã lưu: token đã xóa, access key đã băm."""
    row = session.execute(
        select(NormalizedEvent, RawEvent)
        .join(RawEvent, RawEvent.id == NormalizedEvent.raw_event_id)
        .where(
            RawEvent.dataset_id == find_dataset(session, dataset).id,
            RawEvent.event_id == event_id,
            NormalizedEvent.normalizer_version == NORMALIZER_VERSION,
        )
        .limit(1)
    ).first()
    if row is None:
        raise NotFoundError("Event not found")
    job = session.get(CollectionJob, row[1].collection_job_id) if row[1].collection_job_id else None
    return {
        **event_view(row[0], row[1]),
        "normalizer_version": row[0].normalizer_version,
        "collection_job": job
        and {"id": job.id, "source": job.source, "started_at": job.started_at},
        "payload": row[1].payload,
    }


class PolicyOut(OutputModel):
    policy_type: str
    policy_name: str
    policy_arn: str | None
    policy_version: str | None
    document: dict[str, Any] | None
    observed_at: datetime


@router.get("/identities/{identity_id}/policies")
def get_policies(session: Db, identity_id: uuid.UUID) -> list[PolicyOut]:
    """Policy trong lần chụp mới nhất. document là null khi không đọc được."""
    identity, repository = find_identity(session, identity_id)
    times = repository.policy_times(identity.id)
    if not times:
        return []
    found = repository.policy_job(identity.id, times[-1])
    return repository.policies_in_job(identity.id, found[0]) if found else []


class ApiHours(BaseModel):
    api: str
    # Trung vị theo giờ UTC trong giai đoạn học. null là không có mẫu.
    baseline_median: list[float | None]
    current_max: list[int]


class ValueCount(BaseModel):
    value: str
    baseline: int
    current: int
    is_new: bool | None  # null khi chưa có baseline để so


class BehaviorSegment(BaseModel):
    segment: str
    workload_arn: str | None
    baseline: BaselineSummary | None
    baseline_sufficiency: dict[str, Any] | None
    since: datetime
    until: datetime
    events: int
    outcomes: dict[str, int]
    baseline_outcomes: dict[str, int] | None
    values: dict[str, list[ValueCount]]
    hours: list[ApiHours]


@router.get("/identities/{identity_id}/behavior")
def get_behavior(
    session: Db, identity_id: uuid.UUID, days: Annotated[int, Query(ge=1, le=90)] = 14
) -> list[BehaviorSegment]:
    """Baseline đang duyệt và hành vi sau giai đoạn học, tách theo workload."""
    identity, repository = find_identity(session, identity_id)
    event = NormalizedEvent
    last = session.scalar(
        select(func.max(event.occurred_at)).where(event.identity_id == identity.id)
    )
    if last is None:
        return []
    baselines = {
        row.segment: row
        for row in session.scalars(
            select(BehavioralProfile)
            .where(
                BehavioralProfile.identity_id == identity.id,
                BehavioralProfile.status == ProfileStatus.APPROVED,
            )
            .order_by(BehavioralProfile.version)
        )
    }
    until = last + timedelta(seconds=1)
    earliest = until - timedelta(days=days)
    grouped: dict[str, list] = {segment: [] for segment in baselines}
    batches = iter_events(
        session,
        repository.dataset_id,
        NORMALIZER_VERSION,
        event.identity_id == identity.id,
        event.occurred_at >= earliest,
    )
    for row in (row for batch in batches for row in batch):
        baseline = baselines.get(row.segment)
        if baseline is None or row.observation.occurred_at >= baseline.window_end:
            grouped.setdefault(row.segment, []).append(row.observation)
    return [
        _behavior(session, repository, segment, items, baselines.get(segment), earliest, until)
        for segment, items in sorted(grouped.items())
    ]


def _behavior(
    session: Session,
    repository: DatasetRepository,
    segment: str,
    items: list,
    baseline: BehavioralProfile | None,
    earliest: datetime,
    until: datetime,
) -> BehaviorSegment:
    since = max(earliest, baseline.window_end) if baseline else earliest
    current, count = build_features(items, since, until, coverage_confirmed=False)
    learned = baseline.features if baseline else None
    values = {}
    for name in FEATURES:
        known = learned["values"][name] if learned else {}
        seen = current["values"][name]
        rows = [
            ValueCount(
                value=value,
                baseline=known.get(value, 0),
                current=seen.get(value, 0),
                is_new=(value not in known) if learned else None,
            )
            for value in known.keys() | seen.keys()
        ]
        rows.sort(key=lambda r: (not r.is_new, -(r.current + r.baseline), r.value))
        values[name] = rows[:MAX_VALUES]

    windows: dict[str, Counter[datetime]] = {}
    for item in items:
        if item.api:
            windows.setdefault(item.api, Counter())[item.window] += 1
    learned_hours = learned["frequency"] if learned else {}
    totals = Counter({api: counts.total() for api, counts in windows.items()})
    apis = [api for api, _ in totals.most_common(6)]
    apis += [api for api in learned_hours if api not in apis][: 6 - len(apis)]
    hours = []
    for api in apis:
        highest = [0] * 24
        for window, n in windows.get(api, {}).items():
            highest[window.hour] = max(highest[window.hour], n)
        slots = learned_hours.get(api, {})
        medians = [slots.get(f"any:{hour}", {}).get("median") for hour in range(24)]
        hours.append(ApiHours(api=api, baseline_median=medians, current_max=highest))
    workload = None if segment == UNRESOLVED else repository.get(Workload, uuid.UUID(segment))
    return BehaviorSegment(
        segment=segment,
        workload_arn=workload.arn if workload else None,
        baseline=BaselineSummary.model_validate(baseline) if baseline else None,
        baseline_sufficiency=learned["sufficiency"] if learned else None,
        since=since,
        until=until,
        events=count,
        outcomes=current["outcomes"],
        baseline_outcomes=learned["outcomes"] if learned else None,
        values=values,
        hours=hours,
    )


class ConnectionOut(BaseModel):
    """Thông tin không nhạy cảm. Account được che, không có credential nào ở đây."""

    account: str | None
    regions: list[str]
    cloudtrail_bucket_configured: bool
    organization_trail: bool


class SettingsOut(BaseModel):
    app_mode: str
    problems: list[str]
    collection_mode: str
    aws_enabled_in_env: bool
    aws_active: bool
    connection: ConnectionOut
    baseline: runtime_settings.BaselineSettings
    baseline_defaults: runtime_settings.BaselineSettings
    revision: int
    updated_by: str | None
    updated_at: datetime | None


def _settings_out(session: Session, settings: Settings) -> SettingsOut:
    row = runtime_settings.load(session)
    account = settings.aws_expected_account_id
    return SettingsOut(
        app_mode=settings.app_mode,
        problems=[f"{item.variable}: {item.message}" for item in config_problems(settings)],
        collection_mode=row.collection_mode,
        aws_enabled_in_env=settings.app_mode == "live" and settings.aws_collection_enabled,
        aws_active=runtime_settings.aws_allowed(session, settings),
        connection=ConnectionOut(
            account=f"********{account[-4:]}" if account else None,
            regions=settings.region_list,
            cloudtrail_bucket_configured=settings.cloudtrail_bucket is not None,
            organization_trail=settings.cloudtrail_organization_id is not None,
        ),
        baseline=runtime_settings.BaselineSettings.model_validate(row.baseline),
        baseline_defaults=runtime_settings.BaselineSettings(),
        revision=row.revision,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


@router.get("/settings")
def get_settings(session: Db, request: Request) -> SettingsOut:
    return _settings_out(session, request.app.state.settings)


@router.put("/settings")
def put_settings(
    session: Db, request: Request, body: runtime_settings.SettingsInput, admin: Admin
) -> SettingsOut:
    runtime_settings.update(session, body, admin)
    session.commit()
    return _settings_out(session, request.app.state.settings)
