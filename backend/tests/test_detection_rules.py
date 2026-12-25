import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import AlertPriority, Classification, Confidence
from app.detection.classify import (
    BASE_CLASS,
    EXPLANATIONS,
    RECOMMENDATIONS,
    TITLES,
    Aspect,
    Facet,
    alert_confidence,
    classify,
    event_facet,
    prioritize,
)
from app.detection.correlate import EventFact, PermissionChange, SignalFact, correlate

LOW, MEDIUM, HIGH = Confidence.LOW, Confidence.MEDIUM, Confidence.HIGH
C, P = Classification, AlertPriority
ROLE = uuid.UUID(int=1)
AT = datetime(2026, 1, 27, 1, 5, tzinfo=UTC)
ACTION, NETWORK = "ActionOutsideBusinessScope", "UnexpectedNetworkContext"
FREQUENCY = "UnusualRequestFrequency"


@pytest.mark.parametrize(
    ("rules", "outcome", "facet"),
    [
        ({ACTION}, "succeeded", Facet.SCOPE),
        ({ACTION, NETWORK, "NewAPI"}, "succeeded", Facet.SCOPE),
        ({ACTION, NETWORK}, "denied", Facet.ATTEMPT),
        ({ACTION}, "failed", Facet.ATTEMPT),
        ({ACTION}, "unknown", Facet.INSUFFICIENT),
        ({NETWORK, "NewSource"}, "succeeded", Facet.CONTEXT),
        ({"NewAPI"}, "denied", Facet.BEHAVIOR),
        (set(), "succeeded", None),
    ],
)
def test_every_event_has_at_most_one_facet(rules, outcome, facet):
    assert event_facet(rules, outcome) is facet


OP, S, T, V, PC = (
    Aspect.OPERATION, Aspect.ORIGIN, Aspect.CLIENT, Aspect.VOLUME, Aspect.PERMISSION_CHANGE
)  # fmt: skip


@pytest.mark.parametrize(
    ("facet", "rules", "aspects", "success", "expected"),
    [
        (Facet.SCOPE, {ACTION, "NewAPI"}, {OP}, True, C.BUSINESS_SCOPE_VIOLATION),  # cùng nguồn gốc
        (Facet.SCOPE, {ACTION, "NewClient"}, {OP, T}, True, C.BUSINESS_SCOPE_VIOLATION),
        (Facet.SCOPE, {ACTION, "NewSource"}, {OP, S}, True, C.SUSPECTED_NHI_ABUSE),
        (Facet.SCOPE, {ACTION, FREQUENCY}, {OP, V}, True, C.SUSPECTED_NHI_ABUSE),
        (Facet.SCOPE, {ACTION}, {OP, PC}, True, C.SUSPECTED_NHI_ABUSE),
        (Facet.ATTEMPT, {ACTION, NETWORK}, {OP, S, V}, False, C.ATTEMPTED_SCOPE_VIOLATION),
        (Facet.CONTEXT, {NETWORK, "NewClient"}, {S, T}, True, C.CONTEXT_MISMATCH),
        (Facet.CONTEXT, {NETWORK, "NewClient", "NewAPI"}, {S, T, OP}, True, C.SUSPECTED_NHI_ABUSE),
        (Facet.CONTEXT, {NETWORK, "NewClient", "NewAPI"}, {S, T, OP}, False, C.CONTEXT_MISMATCH),
        (
            Facet.BEHAVIOR,
            {"NewAPI", "NewSource", FREQUENCY},
            {OP, S, V},
            True,
            C.BEHAVIORAL_ANOMALY,
        ),
    ],
)
def test_classification_table(facet, rules, aspects, success, expected):
    assert classify(facet, rules, aspects, success)[0] is expected


@pytest.mark.parametrize(
    ("kind", "actions", "aspects", "rules", "used", "expected"),
    [
        (C.SUSPECTED_NHI_ABUSE, {"s3:DeleteObject"}, (), (), False, P.CRITICAL),
        (C.SUSPECTED_NHI_ABUSE, {"s3:GetObject"}, (), (), False, P.HIGH),
        (C.BUSINESS_SCOPE_VIOLATION, {"s3:PutObject"}, (), (), False, P.HIGH),
        (C.BUSINESS_SCOPE_VIOLATION, {"s3:GetObject"}, (), (), False, P.MEDIUM),
        (C.CONTEXT_MISMATCH, (), (), {"UnmappedWorkload"}, False, P.MEDIUM),
        (C.CONTEXT_MISMATCH, (), (), {NETWORK}, False, P.LOW),
        (C.BEHAVIORAL_ANOMALY, (), {OP, S}, (), False, P.MEDIUM),
        (C.BEHAVIORAL_ANOMALY, (), {OP}, (), False, P.LOW),
        (C.CONFIGURATION_EXPOSURE, (), (), (), True, P.MEDIUM),
        (C.CONFIGURATION_EXPOSURE, (), (), (), False, P.LOW),
        (C.ATTEMPTED_SCOPE_VIOLATION, {"s3:DeleteObject"}, (), (), False, P.LOW),
        (C.INSUFFICIENT_EVIDENCE, (), (), (), False, P.INFO),
    ],
)
def test_priority_table(kind, actions, aspects, rules, used, expected):
    assert prioritize(kind, actions, aspects, rules, used)[0] is expected


def test_suspicion_is_only_as_strong_as_its_weaker_part():
    assert alert_confidence(C.SUSPECTED_NHI_ABUSE, [HIGH], [LOW]) is LOW
    assert alert_confidence(C.SUSPECTED_NHI_ABUSE, [HIGH], [LOW, MEDIUM]) is MEDIUM
    assert alert_confidence(C.SUSPECTED_NHI_ABUSE, [HIGH], [HIGH]) is MEDIUM
    assert alert_confidence(C.BUSINESS_SCOPE_VIOLATION, [MEDIUM, HIGH], []) is HIGH
    assert alert_confidence(C.INSUFFICIENT_EVIDENCE, [HIGH], []) is None


def test_every_class_has_text():
    assert set(TITLES) == set(RECOMMENDATIONS) == set(C)
    assert set(BASE_CLASS) == set(Facet)
    assert {f"facet_{facet.value}" for facet in Facet} <= set(EXPLANATIONS)


# Tương quan


def event(number, minutes=0, session="s1", **changes):
    values = {
        "api": "s3:GetObject",
        "outcome": "succeeded",
        "resource_group": "b/reports/",
        "actions": ("s3:GetObject",),
        **changes,
    }
    return EventFact(
        id=uuid.UUID(int=100 + number),
        cloudtrail_id=uuid.UUID(int=200 + number),
        identity_id=ROLE,
        session_ref=session,
        occurred_at=AT + timedelta(minutes=minutes),
        resource=None,
        source="net:x",
        client="c",
        data_source="synthetic",
        **values,
    )


def signal(rule, target=None, confidence=MEDIUM, matched=True, **changes):
    key = changes.pop("subject_key", f"event:{target.id}" if target else "x")
    return SignalFact(
        id=uuid.uuid5(uuid.NAMESPACE_URL, f"{rule}{key}"),
        rule=rule,
        matched=matched,
        confidence=confidence,
        reasons=("r",),
        limitations=(),
        identity_id=ROLE,
        event_id=target.id if target else None,
        subject_key=key,
        **changes,
    )


def run(signals, events=(), windows=None, changes=()):
    return correlate(signals, {e.id: e for e in events}, windows or {}, changes)


def test_one_event_with_many_signals_gives_one_alert():
    one = event(1)
    [alert] = run([signal(r, one) for r in (ACTION, "NewAPI", "NewResource", "NewClient")], [one])
    assert alert.classification is C.BUSINESS_SCOPE_VIOLATION
    assert len(alert.signals) == 4 and alert.events == [one]


def test_repeats_in_a_session_are_grouped_and_order_does_not_matter():
    events = [event(n, minutes=n) for n in range(5)]
    signals = [signal(ACTION, item) for item in events]
    [alert] = run(signals, events)
    assert len(alert.events) == 5
    [again] = run(signals[::-1], events[::-1])
    assert (again.group_key, again.evidence) == (alert.group_key, alert.evidence)


def test_signs_in_the_same_session_raise_the_violation_but_keep_its_key():
    bad, other = event(1), event(2, minutes=9, api="s3:HeadObject")
    [before] = run([signal(ACTION, bad)], [bad])
    after = run([signal(ACTION, bad), signal(NETWORK, other, LOW)], [bad, other])
    raised = next(alert for alert in after if alert.facet is Facet.SCOPE)
    assert before.classification is C.BUSINESS_SCOPE_VIOLATION
    assert raised.classification is C.SUSPECTED_NHI_ABUSE
    assert raised.group_key == before.group_key
    assert raised.confidence is LOW
    assert raised.evidence["correlation"]["signals"][0]["type"] == NETWORK
    assert len({alert.incident_key for alert in after}) == 1


@pytest.mark.parametrize(
    "other", [event(2, session="s2"), event(2, session=None), event(2, minutes=24 * 60)]
)
def test_other_sessions_or_days_do_not_corroborate(other):
    bad = event(1)
    alerts = run([signal(ACTION, bad), signal(NETWORK, other)], [bad, other])
    assert C.SUSPECTED_NHI_ABUSE not in {alert.classification for alert in alerts}


def test_events_without_session_are_never_merged():
    events = [event(n, session=None) for n in range(2)]
    alerts = run([signal(ACTION, item) for item in events], events)
    assert len(alerts) == 2
    assert all("session_unknown" in {x["code"] for x in a.limitations} for a in alerts)


def test_burst_corroborates_and_joins_the_incident():
    bad, busy = event(1), event(2)
    burst = signal(FREQUENCY, subject_key="window:x")
    alerts = run([signal(ACTION, bad), burst], [bad], {"window:x": [bad, busy]})
    by_facet = {alert.facet: alert for alert in alerts}
    assert by_facet[Facet.SCOPE].classification is C.SUSPECTED_NHI_ABUSE
    assert by_facet[Facet.BEHAVIOR].incident_key == by_facet[Facet.SCOPE].incident_key


@pytest.mark.parametrize(
    ("hours", "expected"),
    [
        (-1, C.SUSPECTED_NHI_ABUSE),
        (-25, C.BUSINESS_SCOPE_VIOLATION),
        (1, C.BUSINESS_SCOPE_VIOLATION),
    ],
)
def test_permission_change_before_a_violation(hours, expected):
    bad = event(1)
    change = PermissionChange(
        ROLE, uuid.UUID(int=9), AT + timedelta(hours=hours), "iam:PutRolePolicy"
    )
    [alert] = run([signal(ACTION, bad)], [bad], changes=[change])
    assert alert.classification is expected
    if hours == -1:
        assert "change_is_not_cause" in {item["code"] for item in alert.limitations}
        assert alert.evidence["correlation"]["permission_changes"][0]["api"] == "iam:PutRolePolicy"


def test_missing_data_is_one_alert_per_identity():
    events = [event(n) for n in range(30)]
    signals = [signal("InsufficientContext", e, None, matched=False) for e in events]
    [alert] = run(signals, events)
    assert alert.classification is C.INSUFFICIENT_EVIDENCE
    assert alert.priority is P.INFO and alert.confidence is None


def test_configuration_alert_knows_whether_excess_was_used():
    excess = signal("ExcessiveDeclaredPermission", confidence=HIGH, subject_key="identity:x")
    [alert] = run([excess])
    assert (alert.classification, alert.priority) == (C.CONFIGURATION_EXPOSURE, P.LOW)
    bad = event(1)
    used = next(a for a in run([excess, signal(ACTION, bad)], [bad]) if not a.events)
    assert used.priority is P.MEDIUM


def test_success_against_the_captured_policy_is_reported_as_contradiction():
    bad = event(1)
    evidence = {"declared_permission": {"decisions": [{"decision": "declared_deny"}]}}
    [alert] = run([signal(ACTION, bad, evidence=evidence)], [bad])
    assert "policy_contradicts_outcome" in {item["code"] for item in alert.limitations}
