"""Gom tín hiệu thành cảnh báo và sự cố. Hàm thuần: cùng đầu vào cho cùng kết quả."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.db.models import AlertPriority, Classification, Confidence
from app.detection.classify import (
    ASPECTS,
    CONFIGURATION_RULE,
    CORROBORATING,
    EXPLANATIONS,
    FREQUENCY_RULE,
    RECOMMENDATIONS,
    SCOPE_RULES,
    TITLES,
    Aspect,
    Facet,
    alert_confidence,
    aspects_of,
    classify,
    event_facet,
    prioritize,
)
from app.schemas import sha256_json

CHANGE_LOOKBACK = timedelta(hours=24)
MAX_LISTED = 20

LIMITATIONS = {
    "suspicion_is_not_proof": "Đây là nghi ngờ cần con người xác minh, không phải kết luận.",
    "denied_is_not_abuse": "Yêu cầu bị từ chối không chứng minh quyền đã bị lạm dụng.",
    "session_unknown": "Không xác định được phiên nên không tương quan với sự kiện khác.",
    "policy_contradicts_outcome": "Policy đã chụp không cho phép thao tác mà AWS đã cho phép. "
    "Policy có thể đã đổi, hoặc quyền đến từ resource-based policy.",
    "change_is_not_cause": "Thay đổi quyền xảy ra trước đó không chứng minh quan hệ nhân quả.",
    "log_may_be_incomplete": "Không thấy sự kiện trong log không chứng minh nó không xảy ra.",
}


@dataclass(frozen=True)
class SignalFact:
    id: UUID
    rule: str
    matched: bool
    confidence: Confidence | None
    reasons: tuple[str, ...]
    limitations: tuple[tuple[str, str], ...]  # (mã, giải thích)
    identity_id: UUID | None
    event_id: UUID | None = None
    subject_key: str = ""
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EventFact:
    id: UUID
    cloudtrail_id: UUID
    identity_id: UUID
    session_ref: str | None
    occurred_at: datetime
    api: str | None
    outcome: str
    resource_group: str | None
    resource: str | None
    source: str | None
    client: str | None
    actions: tuple[str, ...]
    data_source: str


@dataclass(frozen=True)
class PermissionChange:
    identity_id: UUID
    cloudtrail_id: UUID
    occurred_at: datetime
    api: str


@dataclass
class AlertDraft:
    group_key: str
    incident_key: str
    identity_id: UUID | None
    session_ref: str | None
    facet: Facet
    signals: list[SignalFact] = field(default_factory=list)
    events: list[EventFact] = field(default_factory=list)
    classification: Classification = Classification.INSUFFICIENT_EVIDENCE
    priority: AlertPriority = AlertPriority.INFO
    confidence: Confidence | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    limitations: list[dict[str, str]] = field(default_factory=list)

    @property
    def rules(self) -> set[str]:
        return {signal.rule for signal in self.signals if signal.matched}

    @property
    def title(self) -> str:
        return TITLES[self.classification]

    @property
    def recommendations(self) -> list[str]:
        return list(RECOMMENDATIONS[self.classification])


@dataclass
class _Group:
    """Các cảnh báo cùng danh tính, cùng phiên, cùng ngày UTC."""

    alerts: list[AlertDraft] = field(default_factory=list)
    volume: list[SignalFact] = field(default_factory=list)


def _key(*parts: Any) -> str:
    return sha256_json({"key": [str(part) for part in parts]})


def incident_key(event: EventFact) -> str:
    """Cửa sổ ngày UTC cố định để kết quả không đổi khi sự kiện đến muộn hoặc sai thứ tự."""
    if event.session_ref is None:
        return f"event:{event.id}"
    return f"session:{event.identity_id}:{event.session_ref}:{event.occurred_at:%Y-%m-%d}"


def correlate(
    signals: Iterable[SignalFact],
    events: Mapping[UUID, EventFact],
    windows: Mapping[str, list[EventFact]],
    changes: Iterable[PermissionChange],
) -> list[AlertDraft]:
    """windows: subject_key của tín hiệu tần suất -> các sự kiện trong khung giờ đó."""
    by_event: dict[UUID, list[SignalFact]] = defaultdict(list)
    alerts: dict[str, AlertDraft] = {}
    groups: dict[str, _Group] = defaultdict(_Group)

    for signal in sorted(signals, key=lambda s: (s.rule, s.subject_key, str(s.id))):
        if not signal.matched:
            _add_insufficient(alerts, signal)
        elif signal.rule == CONFIGURATION_RULE:
            key = f"configuration:{signal.identity_id}"
            alerts[key] = AlertDraft(
                _key(key), key, signal.identity_id, None, Facet.CONFIGURATION, [signal]
            )
        elif signal.rule == FREQUENCY_RULE:
            _add_volume(alerts, groups, signal, windows.get(signal.subject_key, []))
        elif signal.event_id in events:
            by_event[signal.event_id].append(signal)

    for event_id, matched in by_event.items():
        event = events[event_id]
        facet = event_facet({signal.rule for signal in matched}, event.outcome)
        if facet is Facet.INSUFFICIENT:
            for signal in matched:
                _add_insufficient(alerts, signal)
            continue
        incident = incident_key(event)
        parts = (incident, facet.value, event.api, event.resource_group)
        key = "|".join(map(str, parts))
        if key not in alerts:
            alerts[key] = AlertDraft(
                _key(*parts), incident, event.identity_id, event.session_ref, facet
            )
            groups[incident].alerts.append(alerts[key])
        alerts[key].signals.extend(matched)
        alerts[key].events.append(event)

    by_identity: dict[UUID, list[PermissionChange]] = defaultdict(list)
    for change in changes:
        by_identity[change.identity_id].append(change)
    violated = {alert.identity_id for alert in alerts.values() if alert.facet is Facet.SCOPE}
    for alert in alerts.values():
        alert.events.sort(key=lambda event: (event.occurred_at, str(event.id)))
        _finish(alert, groups.get(alert.incident_key), by_identity, violated)
    return sorted(alerts.values(), key=lambda alert: alert.group_key)


def _add_insufficient(alerts: dict[str, AlertDraft], signal: SignalFact) -> None:
    """Một cảnh báo cho mỗi danh tính, thay vì một cho mỗi sự kiện thiếu dữ liệu."""
    key = f"insufficient:{signal.identity_id or 'unknown'}"
    if key not in alerts:
        alerts[key] = AlertDraft(_key(key), key, signal.identity_id, None, Facet.INSUFFICIENT)
    alerts[key].signals.append(signal)


def _add_volume(
    alerts: dict[str, AlertDraft],
    groups: dict[str, _Group],
    signal: SignalFact,
    events: list[EventFact],
) -> None:
    """Tần suất nói về một khung giờ, nên là cảnh báo riêng nằm trong sự cố của phiên tương ứng."""
    incidents = {incident_key(event) for event in events if event.session_ref}
    single = len(incidents) == 1 and all(event.session_ref for event in events)
    incident = incidents.copy().pop() if single else signal.subject_key
    session_ref = events[0].session_ref if single else None
    key = f"{incident}|{signal.subject_key}"
    alerts[key] = AlertDraft(
        _key(key), incident, signal.identity_id, session_ref, Facet.BEHAVIOR, [signal], list(events)
    )
    # Khung giờ có thể gồm nhiều phiên. Tín hiệu liên quan tới mọi phiên góp mặt.
    for name in incidents or {incident}:
        groups[name].volume.append(signal)
    if single:
        groups[incident].alerts.append(alerts[key])


def _finish(
    alert: AlertDraft,
    group: _Group | None,
    changes: Mapping[UUID, list[PermissionChange]],
    violated: set[UUID | None],
) -> None:
    related = [s for other in (group.alerts if group else []) for s in other.signals]
    related += group.volume if group else []
    related = list({s.id: s for s in [*alert.signals, *related] if s.matched}.values())
    group_rules = {signal.rule for signal in related if signal.matched}
    group_aspects = aspects_of(group_rules)
    recent = _recent_changes(alert, changes)
    if recent:
        group_aspects.add(Aspect.PERMISSION_CHANGE)
    any_success = any(event.outcome == "succeeded" for event in alert.events)

    alert.classification, class_reason = classify(
        alert.facet, group_rules, group_aspects, any_success
    )
    suspected = alert.classification is Classification.SUSPECTED_NHI_ABUSE
    actions = {action for event in alert.events for action in event.actions}
    alert.priority, priority_reason = prioritize(
        alert.classification,
        actions,
        group_aspects,
        alert.rules,
        excess_used=alert.identity_id in violated,
    )
    supporting = [
        signal
        for signal in related
        if ASPECTS.get(signal.rule) in CORROBORATING or ASPECTS.get(signal.rule) is Aspect.CLIENT
    ]
    corroboration = [signal.confidence for signal in supporting]
    if recent:
        corroboration.append(Confidence.LOW)
    alert.confidence = alert_confidence(
        alert.classification, [s.confidence for s in alert.signals if s.matched], corroboration
    )
    own = {signal.id for signal in alert.signals}
    alert.limitations = _limitations(alert, recent if suspected else [])
    alert.evidence = {
        "classification_reason": _explained(class_reason),
        "priority_reason": _explained(priority_reason),
        "aspects": sorted(aspects_of(alert.rules)),
        "actual": _actual(alert),
        "signals": _signal_summary(alert.signals),
        "correlation": {
            "session_known": alert.session_ref is not None,
            "aspects": sorted(group_aspects),
            "signals": _signal_summary(s for s in related if s.id not in own),
            "permission_changes": [
                {
                    "event_id": str(change.cloudtrail_id),
                    "occurred_at": change.occurred_at.isoformat(),
                    "api": change.api,
                }
                for change in recent[:MAX_LISTED]
            ],
        },
    }


def _recent_changes(
    alert: AlertDraft, changes: Mapping[UUID, list[PermissionChange]]
) -> list[PermissionChange]:
    """Quyền của role bị đổi trong 24 giờ trước thao tác đầu tiên của cảnh báo."""
    if alert.facet not in (Facet.SCOPE, Facet.CONTEXT) or not alert.events:
        return []
    first = alert.events[0].occurred_at
    return sorted(
        (
            change
            for change in changes.get(alert.identity_id, [])
            if first - CHANGE_LOOKBACK <= change.occurred_at <= first
        ),
        key=lambda change: (change.occurred_at, str(change.cloudtrail_id)),
    )


def _explained(code: str) -> dict[str, str]:
    return {"code": code, "detail": EXPLANATIONS[code]}


def _actual(alert: AlertDraft) -> dict[str, Any]:
    events = alert.events

    def listed(values: Iterable[str | None]) -> list[dict[str, Any]]:
        counts = Counter(value for value in values if value is not None)
        ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        return [{"value": value, "events": n} for value, n in ordered[:MAX_LISTED]]

    return {
        "events": len(events),
        "apis": listed(event.api for event in events),
        "iam_actions": sorted({action for event in events for action in event.actions}),
        "outcomes": dict(sorted(Counter(event.outcome for event in events).items())),
        "resources": listed(event.resource or event.resource_group for event in events),
        "sources": listed(event.source for event in events),
        "clients": listed(event.client for event in events),
        "event_ids": [str(event.cloudtrail_id) for event in events[:MAX_LISTED]],
        "data_sources": sorted({event.data_source for event in events}),
    }


def _signal_summary(signals: Iterable[SignalFact]) -> list[dict[str, Any]]:
    found: dict[tuple, dict[str, Any]] = {}
    for signal in signals:
        key = (signal.rule, signal.reasons, signal.confidence)
        entry = found.setdefault(
            key,
            {
                "type": signal.rule,
                "reasons": list(signal.reasons),
                "confidence": signal.confidence.value if signal.confidence else None,
                "count": 0,
                "signal_ids": [],
            },
        )
        entry["count"] += 1
        if len(entry["signal_ids"]) < MAX_LISTED:
            entry["signal_ids"].append(str(signal.id))
    return [found[key] for key in sorted(found, key=str)]


def _limitations(alert: AlertDraft, changes: list[PermissionChange]) -> list[dict[str, str]]:
    codes = []
    if alert.classification is Classification.SUSPECTED_NHI_ABUSE:
        codes.append("suspicion_is_not_proof")
    if alert.facet is Facet.ATTEMPT:
        codes.append("denied_is_not_abuse")
    if alert.facet is Facet.CONFIGURATION:
        codes.append("log_may_be_incomplete")
    if alert.facet in (Facet.SCOPE, Facet.ATTEMPT, Facet.CONTEXT) and alert.session_ref is None:
        codes.append("session_unknown")
    if changes:
        codes.append("change_is_not_cause")
    if alert.facet is Facet.SCOPE and any(map(_contradicts, alert.signals)):
        codes.append("policy_contradicts_outcome")
    found = {code: LIMITATIONS[code] for code in codes}
    for signal in alert.signals:
        found.update(signal.limitations)
    return [{"code": code, "detail": detail} for code, detail in found.items()]


def _contradicts(signal: SignalFact) -> bool:
    if signal.rule not in SCOPE_RULES:
        return False
    decisions = signal.evidence.get("declared_permission", {}).get("decisions", [])
    return any(item["decision"] in ("declared_deny", "not_declared") for item in decisions)
