import pytest

from app.analysis.context import (
    DeclaredContext,
    EventContext,
    Match,
    WorkloadObservation,
    analyze_context,
)

ONE = "arn:aws:ec2:us-east-1:111122223333:instance/i-00000000000000001"
TWO = "arn:aws:ec2:us-east-1:111122223333:instance/i-00000000000000002"


def event(**changes):
    values = {
        "source_ip_address": "192.0.2.10",
        "vpc_endpoint_id": None,
        "user_agent": "agent/1",
        "issued_to_workload": None,
        "candidate_instance_id": None,
    }
    return EventContext(**{**values, **changes})


def test_workload_is_unknown_without_evidence_even_if_ip_matches():
    seen = [
        WorkloadObservation(ONE, frozenset({"192.0.2.10"})),
        WorkloadObservation(TWO, frozenset()),
    ]
    result = analyze_context(
        event(candidate_instance_id="i-00000000000000001"), DeclaredContext(workloads=(ONE,)), seen
    )
    assert result.workload_arn is None
    assert (result.workload_match, result.workload_reason) == (Match.UNKNOWN, "session_name_only")
    assert result.evidence["workloads_with_same_address"] == [ONE]
    assert result.evidence["workloads_with_role"] == [ONE, TWO]


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ((ONE,), Match.EXPECTED),
        ((TWO,), Match.UNEXPECTED),
        ((), Match.NOT_DECLARED),
    ],
)
def test_known_workload_is_compared_with_profile(declared, expected):
    result = analyze_context(event(issued_to_workload=ONE), DeclaredContext(workloads=declared), [])
    assert result.workload_match is expected


@pytest.mark.parametrize(
    ("changes", "cidrs", "endpoints", "expected"),
    [
        ({}, ("192.0.2.0/24",), (), Match.EXPECTED),
        ({}, ("198.51.100.0/24",), (), Match.UNEXPECTED),
        ({}, (), (), Match.NOT_DECLARED),
        ({"vpc_endpoint_id": "vpce-1"}, (), ("vpce-1",), Match.EXPECTED),
        ({"vpc_endpoint_id": "vpce-2"}, (), ("vpce-1",), Match.UNEXPECTED),
        ({"vpc_endpoint_id": "AWS Internal"}, (), ("vpce-1",), Match.UNKNOWN),
        ({"source_ip_address": "s3.amazonaws.com"}, ("192.0.2.0/24",), (), Match.UNKNOWN),
        ({"source_ip_address": None}, ("192.0.2.0/24",), (), Match.UNKNOWN),
        ({"source_ip_address": "10.0.0.5"}, (), ("vpce-1",), Match.UNKNOWN),
        ({"source_ip_address": "8.8.8.8"}, (), ("vpce-1",), Match.UNEXPECTED),
    ],
)
def test_network(changes, cidrs, endpoints, expected):
    declared = DeclaredContext(cidrs=cidrs, vpc_endpoints=endpoints)
    assert analyze_context(event(**changes), declared, []).network_match is expected


def test_user_agent_is_informational():
    declared = DeclaredContext(user_agents=("agent/*",))
    assert analyze_context(event(), declared, []).user_agent_match is Match.EXPECTED
    other = analyze_context(event(user_agent="curl"), declared, [])
    assert other.user_agent_match is Match.UNEXPECTED
    assert other.network_match is Match.NOT_DECLARED  # không ảnh hưởng phần khác
