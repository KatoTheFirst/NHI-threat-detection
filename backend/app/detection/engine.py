"""Detection Engine: chạy toàn bộ luồng từ sự kiện thô tới cảnh báo có bằng chứng."""

import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.analysis.baselines import EventRow, iter_events
from app.analysis.profiles import profile_scopes
from app.analysis.service import ALL_CATEGORIES, analyze_dataset
from app.analysis.signal_store import RULE_VERSION, SignalStore
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.db.models import (
    Alert,
    AlertHistory,
    AlertPriority,
    AlertStatus,
    BehavioralProfile,
    BusinessProfile,
    Classification,
    Dataset,
    DetectionSignal,
    EventOutcome,
    IamPolicySnapshot,
    Identity,
    Incident,
    NormalizedEvent,
    PolicyType,
    RawEvent,
    SignalResult,
    alert_events,
    alert_signals,
)
from app.detection.classify import FREQUENCY_RULE, Facet
from app.detection.correlate import (
    AlertDraft,
    EventFact,
    PermissionChange,
    SignalFact,
    correlate,
)
from app.normalization import normalize_pending
from app.schemas import sha256_json

ENGINE_VERSION = "engine-1"
SYSTEM = "system"
CHUNK = 1000
# Thứ tự nghiêm trọng, dùng để chọn phân loại đại diện của sự cố và nhận biết cảnh báo leo thang.
CLASS_ORDER = list(Classification)
PRIORITY_ORDER = list(AlertPriority)


def _chunks(items: Sequence[Any]) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), CHUNK):
        yield items[start : start + CHUNK]


def alert_snapshot(alert: Alert) -> dict[str, Any]:
    return {
        "status": alert.status.value,
        "resolution": alert.resolution.value if alert.resolution else None,
        "classification": alert.classification.value,
        "priority": alert.priority.value,
        "confidence": alert.confidence.value if alert.confidence else None,
        "is_current": alert.is_current,
        "event_count": alert.event_count,
        "evidence": alert.evidence,
    }


def add_history(session: Session, alert: Alert, kind: str, actor_ref: str, reason: str) -> None:
    session.add(
        AlertHistory(
            dataset_id=alert.dataset_id,
            alert_id=alert.id,
            revision=alert.revision,
            kind=kind,
            actor_ref=actor_ref,
            reason=reason,
            occurred_at=datetime.now(UTC),
            snapshot=alert_snapshot(alert),
        )
    )


class DetectionEngine:
    def __init__(self, session: Session, dataset: Dataset) -> None:
        self.session, self.dataset = session, dataset
        self.dataset_id = dataset.id
        self.summary: Counter[str] = Counter()

    def run(self) -> dict[str, int]:
        """Chạy lại với cùng dữ liệu không tạo cảnh báo hay lịch sử mới."""
        # Bước 1-2: chuẩn hóa và xác định NHI cho sự kiện chưa xử lý.
        self.summary["events_normalized"] = normalize_pending(self.session, self.dataset_id)
        # Bước 3-7: policy, hồ sơ nghiệp vụ, baseline, ngữ cảnh và tín hiệu.
        signals = analyze_dataset(self.session, self.dataset, NORMALIZER_VERSION)
        self.summary.update({f"signals.{name}": count for name, count in signals.items()})
        # Bước 8-10: tương quan, phân loại, lưu. Cả phần này nằm trong một transaction.
        SignalStore(self.session, self.dataset_id, {}, {}).lock()
        drafts = self._correlate()
        self._save(drafts)
        self.session.commit()
        return dict(sorted(self.summary.items()))

    # Đọc

    def _correlate(self) -> list[AlertDraft]:
        facts = self._signals()
        matched = [fact for fact in facts if fact.matched]
        event_ids = sorted({fact.event_id for fact in matched if fact.event_id}, key=str)
        events: dict[uuid.UUID, EventFact] = {}
        for chunk in _chunks(event_ids):
            events.update(self._events(NormalizedEvent.id.in_(chunk)))
        windows = {
            fact.subject_key: self._window_events(fact)
            for fact in matched
            if fact.rule == FREQUENCY_RULE
        }
        drafts = correlate(facts, events, windows, self._permission_changes())
        self._add_expected(drafts)
        return drafts

    def _signals(self) -> list[SignalFact]:
        store = SignalStore(self.session, self.dataset_id, ALL_CATEGORIES, {})
        return [
            SignalFact(
                id=signal.id,
                rule=rule,
                matched=signal.result is SignalResult.MATCH,
                confidence=signal.confidence,
                reasons=tuple(item["code"] for item in signal.reasons),
                limitations=tuple((item["code"], item["detail"]) for item in signal.limitations),
                identity_id=signal.identity_id,
                event_id=signal.normalized_event_id,
                subject_key=key,
                evidence=signal.evidence,
            )
            for key, by_rule in store.current(ALL_CATEGORIES).items()
            for rule, signal in by_rule.items()
            if signal.result is not SignalResult.NO_MATCH
        ]

    def _events(self, *conditions: Any) -> dict[uuid.UUID, EventFact]:
        batches = iter_events(self.session, self.dataset_id, NORMALIZER_VERSION, *conditions)
        return {row.id: _event_fact(row) for batch in batches for row in batch}

    def _window_events(self, fact: SignalFact) -> list[EventFact]:
        start = datetime.fromisoformat(fact.evidence["window_start"])
        source, _, name = fact.evidence["api"].partition(":")
        segment = fact.evidence["baseline"]["segment"]
        event = NormalizedEvent
        workload = (
            event.workload_id.is_(None)
            if segment == "unresolved"
            else event.workload_id == uuid.UUID(segment)
        )
        found = self._events(
            event.identity_id == fact.identity_id,
            event.event_source == source,
            event.event_name == name,
            event.occurred_at >= start,
            event.occurred_at < start + timedelta(hours=1),
            workload,
        )
        return list(found.values())

    def _permission_changes(self) -> list[PermissionChange]:
        """Management event đổi quyền thành công, gắn với role bị đổi, không phải role thực hiện.

        Tên role là duy nhất trong một account. Managed policy được nối qua các role đang gắn nó
        trong những lần chụp đã có.
        """
        event, by_role = NormalizedEvent, (NormalizedEvent.resource_type == "iam_role")
        attached = (
            select(IamPolicySnapshot.identity_id, IamPolicySnapshot.policy_arn)
            .where(
                IamPolicySnapshot.dataset_id == self.dataset_id,
                IamPolicySnapshot.policy_type != PolicyType.TRUST,
                IamPolicySnapshot.policy_arn.is_not(None),
            )
            .distinct()
            .subquery()
        )
        base = (
            select(Identity.id, RawEvent.event_id, event.occurred_at, event.event_name)
            .select_from(event)
            .join(RawEvent, RawEvent.id == event.raw_event_id)
            .where(
                event.dataset_id == self.dataset_id,
                event.normalizer_version == NORMALIZER_VERSION,
                event.event_source == "iam.amazonaws.com",
                event.outcome == EventOutcome.SUCCEEDED,
            )
        )
        roles = base.join(
            Identity,
            (Identity.dataset_id == event.dataset_id)
            & (Identity.name == event.resource_name)
            & (Identity.account_id == RawEvent.account_id),
        ).where(by_role)
        policies = (
            base.join(attached, attached.c.policy_arn == event.resource_arn)
            .join(Identity, Identity.id == attached.c.identity_id)
            .where(event.resource_type == "iam_policy")
        )
        rows = [*self.session.execute(roles), *self.session.execute(policies)]
        return [PermissionChange(row[0], row[1], row[2], f"iam:{row[3]}") for row in rows]

    def _add_expected(self, drafts: list[AlertDraft]) -> None:
        """Bổ sung danh tính, phạm vi kỳ vọng và nguồn dữ liệu vào bằng chứng."""
        identities = {
            row.id: row
            for row in self.session.scalars(
                select(Identity).where(Identity.dataset_id == self.dataset_id)
            )
        }
        links = self._signal_links()
        profiles = {
            row.id: row
            for row in self.session.scalars(
                select(BusinessProfile).where(BusinessProfile.dataset_id == self.dataset_id)
            )
        }
        baselines = {
            row.id: row
            for row in self.session.scalars(
                select(BehavioralProfile).where(BehavioralProfile.dataset_id == self.dataset_id)
            )
        }
        for draft in drafts:
            identity = identities.get(draft.identity_id)
            used = [links[signal.id] for signal in draft.signals]
            draft.evidence["identity"] = identity and {
                "id": str(identity.id),
                "arn": identity.arn,
                "aws_unique_id": identity.aws_unique_id,
                "name": identity.name,
            }
            draft.evidence["expected"] = {
                "business_profiles": [
                    _profile(profiles[key]) for key in sorted({p for p, _ in used if p}, key=str)
                ],
                "baselines": [
                    _baseline(baselines[key]) for key in sorted({b for _, b in used if b}, key=str)
                ],
            }
            draft.evidence["dataset"] = {
                "name": self.dataset.name,
                "data_status": self.dataset.data_status.value,
            }
            if draft.facet is Facet.CONFIGURATION:
                evidence = draft.signals[0].evidence
                draft.evidence["configuration"] = {
                    name: evidence.get(name) for name in ("excess", "excess_count", "policies")
                }
            if draft.facet is Facet.INSUFFICIENT:
                draft.evidence["missing"] = sorted({r for s in draft.signals for r in s.reasons})
            policies = {
                (policy["policy"], policy["policy_version"], policy["sha256"])
                for signal in draft.signals
                for policy in signal.evidence.get("declared_permission", {}).get("policies", [])
            }
            draft.evidence["policy_versions"] = [
                {"policy": name, "version": version, "sha256": digest}
                for name, version, digest in sorted(policies, key=str)
            ]

    def _signal_links(self) -> dict[uuid.UUID, tuple[uuid.UUID | None, uuid.UUID | None]]:
        signal = DetectionSignal
        rows = self.session.execute(
            select(signal.id, signal.business_profile_id, signal.behavioral_profile_id).where(
                signal.dataset_id == self.dataset_id, signal.rule_version == RULE_VERSION
            )
        )
        return {row[0]: (row[1], row[2]) for row in rows}

    # Lưu

    def _save(self, drafts: list[AlertDraft]) -> None:
        now = datetime.now(UTC)
        existing = {
            alert.group_key: alert
            for alert in self.session.scalars(
                select(Alert).where(Alert.dataset_id == self.dataset_id)
            )
        }
        incidents = self._save_incidents(drafts)
        for draft in drafts:
            alert = existing.pop(draft.group_key, None)
            self._save_alert(alert, draft, incidents.get(draft.incident_key), now)
            self.summary[f"alerts.{draft.classification.value}"] += 1
        for alert in existing.values():
            if alert.is_current:
                # Không xóa và không tự đóng: người phân tích có thể đang xử lý.
                alert.is_current = False
                alert.revision += 1
                add_history(self.session, alert, "evidence", SYSTEM, "no_longer_supported")
                self.summary["alerts_no_longer_supported"] += 1

    def _save_incidents(self, drafts: list[AlertDraft]) -> dict[str, uuid.UUID]:
        groups: dict[str, list[AlertDraft]] = {}
        for draft in drafts:
            if draft.events:
                groups.setdefault(draft.incident_key, []).append(draft)
        existing = {
            incident.group_key: incident
            for incident in self.session.scalars(
                select(Incident).where(Incident.dataset_id == self.dataset_id)
            )
        }
        result = {}
        for key, members in groups.items():
            incident = existing.pop(key, None)
            if incident is None:
                incident = Incident(dataset_id=self.dataset_id, id=uuid.uuid4(), group_key=key)
                self.session.add(incident)
            times = [event.occurred_at for draft in members for event in draft.events]
            incident.identity_id = members[0].identity_id
            incident.session_ref = members[0].session_ref
            incident.classification = min(
                (draft.classification for draft in members), key=CLASS_ORDER.index
            )
            incident.priority = min((draft.priority for draft in members), key=PRIORITY_ORDER.index)
            incident.alert_count = len(members)
            incident.first_event_at, incident.last_event_at = min(times), max(times)
            incident.is_current = True
            result[key] = incident.id
        for incident in existing.values():
            incident.is_current = False
        self.session.flush()
        self.summary["incidents"] = len(result)
        return result

    def _save_alert(
        self,
        alert: Alert | None,
        draft: AlertDraft,
        incident_id: uuid.UUID | None,
        now: datetime,
    ) -> None:
        signal_ids = {signal.id for signal in draft.signals}
        event_ids = {event.id for event in draft.events}
        digest = sha256_json(
            {
                "classification": draft.classification.value,
                "priority": draft.priority.value,
                "confidence": draft.confidence.value if draft.confidence else None,
                "evidence": draft.evidence,
                "limitations": draft.limitations,
                "signals": sorted(map(str, signal_ids)),
                "events": sorted(map(str, event_ids)),
                "engine": ENGINE_VERSION,
            }
        )
        if alert is not None and alert.content_digest == digest and alert.is_current:
            return
        created = alert is None
        escalated = added = False
        if created:
            alert = Alert(
                id=uuid.uuid4(),
                dataset_id=self.dataset_id,
                group_key=draft.group_key,
                identity_id=draft.identity_id,
                status=AlertStatus.OPEN,
                revision=1,
            )
            self.session.add(alert)
        else:
            alert.revision += 1
            escalated = CLASS_ORDER.index(draft.classification) < CLASS_ORDER.index(
                alert.classification
            )
            known = self.session.scalars(
                select(alert_events.c.normalized_event_id).where(
                    alert_events.c.alert_id == alert.id
                )
            )
            added = bool(event_ids - set(known))

        alert.incident_id = incident_id
        alert.title = draft.title
        alert.classification, alert.priority = draft.classification, draft.priority
        alert.confidence, alert.evidence = draft.confidence, draft.evidence
        alert.limitations, alert.recommendations = draft.limitations, draft.recommendations
        alert.engine_version, alert.content_digest = ENGINE_VERSION, digest
        alert.event_count, alert.is_current = len(event_ids), True
        if draft.events:
            alert.first_event_at = draft.events[0].occurred_at
            alert.last_event_at = draft.events[-1].occurred_at
        elif created:  # cấu hình hoặc thiếu dữ liệu: không gắn với một sự kiện cụ thể
            alert.first_event_at = alert.last_event_at = now

        reason = "created" if created else "evidence_changed"
        if alert.status is AlertStatus.CLOSED and (escalated or added):
            # Bằng chứng mới sau khi đóng phải được nhìn thấy lại.
            alert.status, alert.resolution = AlertStatus.OPEN, None
            reason = "reopened_by_new_evidence"
        self.session.flush()
        self._replace_links(alert, signal_ids, event_ids)
        add_history(self.session, alert, "created" if created else "evidence", SYSTEM, reason)
        self.summary["alerts_created" if created else "alerts_updated"] += 1

    def _replace_links(
        self, alert: Alert, signal_ids: set[uuid.UUID], event_ids: set[uuid.UUID]
    ) -> None:
        """Liên kết phản ánh bằng chứng hiện tại. Bằng chứng cũ nằm trong alert_history."""
        for table, column, ids in (
            (alert_signals, "signal_id", signal_ids),
            (alert_events, "normalized_event_id", event_ids),
        ):
            self.session.execute(delete(table).where(table.c.alert_id == alert.id))
            rows = [
                {"dataset_id": self.dataset_id, "alert_id": alert.id, column: item}
                for item in sorted(ids, key=str)
            ]
            for chunk in _chunks(rows):
                self.session.execute(insert(table), chunk)


def _event_fact(row: EventRow) -> EventFact:
    item = row.observation
    return EventFact(
        row.id,
        row.event_id,
        row.identity_id,
        row.session_ref,
        item.occurred_at,
        item.api,
        item.outcome.value,
        item.resource,
        row.resource,
        item.source,
        item.client,
        row.iam_actions,
        row.data_source,
    )


def _profile(profile: BusinessProfile) -> dict[str, Any]:
    return {
        "id": str(profile.id),
        "version": profile.version,
        "purpose": profile.purpose,
        "approver_ref": profile.approver_ref,
        "scopes": [
            {
                "action": scope.action,
                "bucket": scope.bucket,
                "prefix": scope.prefix,
                "workload_arn": scope.workload_arn,
            }
            for scope in profile_scopes(profile)
        ],
        "expected_workloads": profile.expected_workloads,
        "approved_cidrs": profile.approved_cidrs,
        "approved_vpc_endpoints": profile.approved_vpc_endpoints,
    }


def _baseline(baseline: BehavioralProfile) -> dict[str, Any]:
    return {
        "id": str(baseline.id),
        "version": baseline.version,
        "segment": baseline.segment,
        "window_start": baseline.window_start.isoformat(),
        "window_end": baseline.window_end.isoformat(),
        "events": baseline.sample_count,
        "apis": sorted(baseline.features["values"]["apis"])[:50],
    }


def related_events(
    session: Session, alert: Alert, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    """Sự kiện gây cảnh báo và các sự kiện khác cùng phiên trong cùng khoảng thời gian.

    Không rõ phiên thì chỉ trả các sự kiện gây cảnh báo.
    """
    event = NormalizedEvent
    triggers = select(alert_events.c.normalized_event_id).where(alert_events.c.alert_id == alert.id)
    sessions = set(
        session.scalars(select(event.session_ref).where(event.id.in_(triggers)).distinct())
    ) - {None}
    margin = timedelta(hours=1)
    condition = event.id.in_(triggers)
    if sessions:
        condition = or_(
            condition,
            event.session_ref.in_(sessions)
            & (event.occurred_at >= alert.first_event_at - margin)
            & (event.occurred_at <= alert.last_event_at + margin)
            & (event.normalizer_version == NORMALIZER_VERSION),
        )
    condition = (event.dataset_id == alert.dataset_id) & condition
    total = session.scalar(select(func.count()).select_from(event).where(condition))
    rows = session.execute(
        select(event, RawEvent, event.id.in_(triggers))
        .join(RawEvent, RawEvent.id == event.raw_event_id)
        .where(condition)
        .order_by(event.id.in_(triggers).desc(), event.occurred_at, event.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        {"relation": "trigger" if is_trigger else "same_session", **event_view(item, raw)}
        for item, raw, is_trigger in rows
    ], total


def event_view(item: NormalizedEvent, raw: RawEvent) -> dict[str, Any]:
    return {
        "event_id": raw.event_id,
        "identity_id": item.identity_id,
        "occurred_at": item.occurred_at,
        "received_at": item.received_at,
        "event_source": item.event_source,
        "event_name": item.event_name,
        "iam_actions": item.iam_actions,
        "outcome": item.outcome,
        "error_code": item.error_code,
        "resource_name": item.resource_name,
        "resource_arn": item.resource_arn,
        "source_ip_address": item.source_ip_address,
        "vpc_endpoint_id": item.vpc_endpoint_id,
        "user_agent": item.user_agent,
        "unknown_fields": item.unknown_fields,
        "data_source": raw.source,
        "source_ref": raw.source_ref,
        "payload_sha256": raw.payload_sha256,
    }
