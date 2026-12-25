"""API tín hiệu, cảnh báo, sự cố và chi tiết danh tính. Mọi đường dẫn cần quyền quản trị."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import case, func, select, tuple_
from sqlalchemy.orm import Session

from app.analysis.profiles import effective_profile
from app.analysis.service import ALL_CATEGORIES, ALL_DETAILS
from app.analysis.signal_store import current_signal_ids
from app.api.auth import Admin, require_admin
from app.api.baselines import BaselineSummary
from app.api.profiles import Db, IdentityOut, OutputModel, ProfileOut, find_dataset, find_identity
from app.core.errors import InvalidInputError, NotFoundError
from app.db.models import (
    Alert,
    AlertHistory,
    AlertPriority,
    AlertResolution,
    AlertStatus,
    BehavioralProfile,
    Classification,
    Confidence,
    DetectionSignal,
    Incident,
    NormalizedEvent,
    ProfileStatus,
    SignalCategory,
    SignalResult,
    Workload,
    WorkloadSnapshot,
)
from app.detection.engine import related_events
from app.detection.workflow import StatusChange, change_status

router = APIRouter(tags=["detection"], dependencies=[Depends(require_admin)])
Limit = Annotated[int, Query(ge=1, le=100)]


class SignalOut(OutputModel):
    id: uuid.UUID
    type: str
    category: SignalCategory
    result: SignalResult
    confidence: Confidence | None
    identity_id: uuid.UUID | None
    revision: int
    reasons: list[dict[str, str]]
    limitations: list[dict[str, str]]
    evidence: dict[str, Any]
    created_at: datetime


class SignalPage(BaseModel):
    items: list[SignalOut]
    next_cursor: uuid.UUID | None


class AlertSummary(OutputModel):
    id: uuid.UUID
    incident_id: uuid.UUID | None
    identity_id: uuid.UUID | None
    title: str
    classification: Classification
    priority: AlertPriority
    confidence: Confidence | None
    status: AlertStatus
    resolution: AlertResolution | None
    is_current: bool
    revision: int
    event_count: int
    first_event_at: datetime
    last_event_at: datetime


class AlertPage(BaseModel):
    items: list[AlertSummary]
    next_cursor: uuid.UUID | None


class AlertDetail(AlertSummary):
    engine_version: str
    evidence: dict[str, Any]
    limitations: list[dict[str, str]]
    # Dành cho con người. Hệ thống không tự thực hiện.
    recommendations: list[str]
    signals: list[SignalOut]
    # Giải thích cho các mã lý do trong evidence.
    reason_details: dict[str, str]


class HistoryOut(OutputModel):
    revision: int
    kind: str
    actor_ref: str
    reason: str
    occurred_at: datetime
    snapshot: dict[str, Any]


class EventPage(BaseModel):
    items: list[dict[str, Any]]
    total: int
    next_offset: int | None


class IncidentOut(OutputModel):
    id: uuid.UUID
    identity_id: uuid.UUID
    classification: Classification
    priority: AlertPriority
    alert_count: int
    is_current: bool
    first_event_at: datetime
    last_event_at: datetime


class IncidentPage(BaseModel):
    items: list[IncidentOut]
    next_cursor: uuid.UUID | None


class IncidentDetail(IncidentOut):
    alerts: list[AlertSummary]


def _signal(row: DetectionSignal) -> SignalOut:
    return SignalOut(
        **{name: getattr(row, name) for name in SignalOut.model_fields if hasattr(row, name)},
        type=row.rule_id,
        revision=row.input_revision,
    )


def _page(session: Session, query, model, moment, cursor: uuid.UUID | None, limit: int, *first):
    """Mới nhất trước, sau các khóa trong first. cursor là id của dòng cuối trang trước."""
    keys = (*first, moment, model.id)
    if cursor:
        last = session.execute(select(*keys).where(model.id == cursor)).first()
        if last is None:
            raise InvalidInputError("Unknown cursor")
        query = query.where(tuple_(*keys) < tuple(last))
    rows = list(session.scalars(query.order_by(*(key.desc() for key in keys)).limit(limit + 1)))
    return rows[:limit], rows[limit - 1].id if len(rows) > limit else None


def _alert(session: Session, alert_id: uuid.UUID) -> Alert:
    alert = session.get(Alert, alert_id)
    if alert is None:
        raise NotFoundError("Alert not found")
    return alert


@router.get("/signals")
def list_signals(
    session: Db,
    dataset: str,
    type: str | None = None,
    identity_id: uuid.UUID | None = None,
    cursor: uuid.UUID | None = None,
    limit: Limit = 25,
) -> SignalPage:
    """Kết quả hiện hành của từng quy tắc, không gồm no_match và bản đã bị thay thế."""
    if type is not None and type not in ALL_CATEGORIES:
        raise InvalidInputError("Unknown signal type")
    signal = DetectionSignal
    query = select(signal).where(
        signal.id.in_(current_signal_ids(find_dataset(session, dataset).id)),
        signal.result != SignalResult.NO_MATCH,
    )
    if type:
        query = query.where(signal.rule_id == type)
    if identity_id:
        query = query.where(signal.identity_id == identity_id)
    rows, following = _page(session, query, signal, signal.created_at, cursor, limit)
    return SignalPage(items=[_signal(row) for row in rows], next_cursor=following)


def _urgency():
    """Số lớn hơn là nên xem trước."""
    levels = list(reversed(AlertPriority))
    return case({level: rank for rank, level in enumerate(levels)}, value=Alert.priority)


@router.get("/alerts")
def list_alerts(
    session: Db,
    dataset: str,
    status: AlertStatus | None = None,
    classification: Classification | None = None,
    priority: AlertPriority | None = None,
    identity_id: uuid.UUID | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    include_outdated: bool = False,
    order: Literal["time", "priority"] = "time",
    cursor: uuid.UUID | None = None,
    limit: Limit = 25,
) -> AlertPage:
    query = select(Alert).where(Alert.dataset_id == find_dataset(session, dataset).id)
    filters = {
        Alert.status: status,
        Alert.classification: classification,
        Alert.priority: priority,
        Alert.identity_id: identity_id,
    }
    for column, value in filters.items():
        if value is not None:
            query = query.where(column == value)
    if since:
        query = query.where(Alert.last_event_at >= since)
    if until:
        query = query.where(Alert.first_event_at < until)
    if not include_outdated:
        query = query.where(Alert.is_current)
    first = [_urgency()] if order == "priority" else []
    rows, following = _page(session, query, Alert, Alert.last_event_at, cursor, limit, *first)
    return AlertPage(items=rows, next_cursor=following)


@router.get("/alerts/{alert_id}")
def get_alert(session: Db, alert_id: uuid.UUID) -> AlertDetail:
    alert = _alert(session, alert_id)
    summary = AlertSummary.model_validate(alert).model_dump()
    groups = [*alert.evidence["signals"], *alert.evidence["correlation"]["signals"]]
    codes = {code for group in groups for code in group["reasons"]}
    signals = sorted(alert.signals, key=lambda s: (s.rule_id, str(s.id)))[:100]
    return AlertDetail(
        **summary,
        engine_version=alert.engine_version,
        evidence=alert.evidence,
        limitations=alert.limitations,
        recommendations=alert.recommendations,
        signals=[_signal(signal) for signal in signals],
        reason_details={code: ALL_DETAILS[code] for code in sorted(codes) if code in ALL_DETAILS},
    )


@router.get("/alerts/{alert_id}/events")
def get_alert_events(
    session: Db,
    alert_id: uuid.UUID,
    limit: Limit = 25,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> EventPage:
    items, total = related_events(session, _alert(session, alert_id), limit, offset)
    following = offset + limit
    return EventPage(items=items, total=total, next_offset=following if following < total else None)


@router.get("/alerts/{alert_id}/history")
def get_alert_history(session: Db, alert_id: uuid.UUID) -> list[HistoryOut]:
    _alert(session, alert_id)
    return list(
        session.scalars(
            select(AlertHistory)
            .where(AlertHistory.alert_id == alert_id)
            .order_by(AlertHistory.revision, AlertHistory.occurred_at)
        )
    )


@router.patch("/alerts/{alert_id}")
def update_alert(session: Db, alert_id: uuid.UUID, body: StatusChange, admin: Admin) -> AlertDetail:
    change_status(session, _alert(session, alert_id), body, admin)
    session.commit()
    return get_alert(session, alert_id)


@router.get("/incidents")
def list_incidents(
    session: Db,
    dataset: str,
    identity_id: uuid.UUID | None = None,
    cursor: uuid.UUID | None = None,
    limit: Limit = 25,
) -> IncidentPage:
    query = select(Incident).where(
        Incident.dataset_id == find_dataset(session, dataset).id, Incident.is_current
    )
    if identity_id:
        query = query.where(Incident.identity_id == identity_id)
    rows, following = _page(session, query, Incident, Incident.last_event_at, cursor, limit)
    return IncidentPage(items=rows, next_cursor=following)


@router.get("/incidents/{incident_id}")
def get_incident(session: Db, incident_id: uuid.UUID) -> IncidentDetail:
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError("Incident not found")
    alerts = session.scalars(
        select(Alert)
        .where(Alert.incident_id == incident.id, Alert.is_current)
        .order_by(Alert.first_event_at, Alert.id)
    )
    return IncidentDetail(
        **IncidentOut.model_validate(incident).model_dump(),
        alerts=[AlertSummary.model_validate(alert) for alert in alerts],
    )


class WorkloadOut(BaseModel):
    arn: str
    observed_at: datetime
    state: str | None


class IdentityDetail(BaseModel):
    identity: IdentityOut
    # Workload dùng role trong lần chụp gần nhất. Có thể nhiều hơn một.
    workloads: list[WorkloadOut]
    active_profile: ProfileOut | None
    baselines: list[BaselineSummary]
    first_event_at: datetime | None
    last_event_at: datetime | None
    events: int
    open_alerts: dict[str, int]
    unknown_reasons: list[str]


@router.get("/identities/{identity_id}")
def get_identity(session: Db, identity_id: uuid.UUID) -> IdentityDetail:
    identity, _ = find_identity(session, identity_id)
    snapshot, event, baseline = WorkloadSnapshot, NormalizedEvent, BehavioralProfile
    latest = (
        select(snapshot.collection_job_id)
        .where(snapshot.dataset_id == identity.dataset_id)
        .order_by(snapshot.observed_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    workloads = session.execute(
        select(Workload.arn, snapshot.observed_at, snapshot.state)
        .join(snapshot, snapshot.workload_id == Workload.id)
        .where(snapshot.identity_id == identity.id, snapshot.collection_job_id == latest)
        .order_by(Workload.arn)
    ).all()
    count, first, last = session.execute(
        select(
            func.count(event.raw_event_id.distinct()),
            func.min(event.occurred_at),
            func.max(event.occurred_at),
        ).where(event.identity_id == identity.id)
    ).one()
    baselines = session.scalars(
        select(baseline)
        .where(baseline.identity_id == identity.id, baseline.status == ProfileStatus.APPROVED)
        .order_by(baseline.segment)
    ).all()
    counts = session.execute(
        select(Alert.classification, func.count())
        .where(
            Alert.identity_id == identity.id,
            Alert.is_current,
            Alert.status != AlertStatus.CLOSED,
        )
        .group_by(Alert.classification)
    )
    profile = effective_profile(session, identity.id, datetime.now(UTC))
    missing = {
        "no_workload_observed": not workloads,
        "no_approved_profile": profile is None,
        "no_approved_baseline": not baselines,
        "no_events": not count,
    }
    return IdentityDetail(
        identity=IdentityOut.model_validate(identity),
        workloads=[
            WorkloadOut(arn=arn, observed_at=observed, state=state)
            for arn, observed, state in workloads
        ],
        active_profile=ProfileOut.model_validate(profile) if profile else None,
        baselines=[BaselineSummary.model_validate(item) for item in baselines],
        first_event_at=first,
        last_event_at=last,
        events=count,
        open_alerts={kind.value: n for kind, n in counts},
        unknown_reasons=[name for name, is_missing in missing.items() if is_missing],
    )
