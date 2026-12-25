"""Đối chiếu một sự kiện với ngữ cảnh đã biết. Hàm thuần.

IP và User Agent do phía gọi hoặc mạng trung gian quyết định, nên chỉ là thông tin tham khảo.
Không kết luận nào về nguồn gốc danh tính được đưa ra chỉ từ hai trường này.
"""

import ipaddress
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.analysis.policy import glob_match


class Match(StrEnum):
    EXPECTED = "expected"
    UNEXPECTED = "unexpected"
    NOT_DECLARED = "not_declared"  # hồ sơ không khai báo phần này
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class WorkloadObservation:
    """Workload dùng role trong lần chụp gần thời điểm sự kiện."""

    arn: str
    addresses: frozenset[str]


@dataclass(frozen=True)
class EventContext:
    source_ip_address: str | None
    vpc_endpoint_id: str | None
    user_agent: str | None
    issued_to_workload: str | None  # instance được cấp credential theo CloudTrail
    candidate_instance_id: str | None  # suy từ tên phiên


@dataclass(frozen=True)
class DeclaredContext:
    workloads: tuple[str, ...] = ()
    cidrs: tuple[str, ...] = ()
    vpc_endpoints: tuple[str, ...] = ()
    user_agents: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContextResult:
    workload_arn: str | None
    workload_match: Match
    workload_reason: str
    network_match: Match
    network_reason: str
    user_agent_match: Match
    evidence: dict[str, Any] = field(default_factory=dict)


def parse_ip(value: str | None):
    try:
        return ipaddress.ip_address(value) if value else None
    except ValueError:
        return None  # CloudTrail có thể ghi tên dịch vụ thay cho IP


def analyze_context(
    event: EventContext,
    declared: DeclaredContext | None,
    observed_workloads: list[WorkloadObservation],
) -> ContextResult:
    """declared là None khi không có hồ sơ đã duyệt."""
    address = parse_ip(event.source_ip_address)
    workload_match, workload_reason = _workload(event, declared)
    network_match, network_reason = _network(event, address, declared)
    evidence = {
        "source_ip_address": event.source_ip_address,
        "source_kind": _kind(address, event.source_ip_address),
        "vpc_endpoint_id": event.vpc_endpoint_id,
        "user_agent": event.user_agent,
        "credentials_issued_to": event.issued_to_workload,
        "session_name_candidate": event.candidate_instance_id,
        "workloads_with_role": sorted(w.arn for w in observed_workloads),
        # Trùng địa chỉ chỉ là dấu hiệu phù hợp. Không trùng cũng có thể do NAT hoặc proxy.
        "workloads_with_same_address": sorted(
            w.arn for w in observed_workloads if address and str(address) in w.addresses
        ),
    }
    return ContextResult(
        event.issued_to_workload,
        workload_match,
        workload_reason,
        network_match,
        network_reason,
        _user_agent(event, declared),
        evidence,
    )


def _kind(address, raw: str | None) -> str:
    if address is None:
        return "service_or_invalid" if raw else "missing"
    return "public" if address.is_global else "non_public"


def _workload(event: EventContext, declared: DeclaredContext | None) -> tuple[Match, str]:
    if event.issued_to_workload is None:
        reason = "session_name_only" if event.candidate_instance_id else "no_workload_evidence"
        return Match.UNKNOWN, reason
    if declared is None or not declared.workloads:
        return Match.NOT_DECLARED, "no_expected_workloads"
    if event.issued_to_workload in declared.workloads:
        return Match.EXPECTED, "workload_in_profile"
    return Match.UNEXPECTED, "workload_not_in_profile"


def _network(event: EventContext, address, declared: DeclaredContext | None) -> tuple[Match, str]:
    if declared is None or not (declared.cidrs or declared.vpc_endpoints):
        return Match.NOT_DECLARED, "no_approved_network"
    endpoint = event.vpc_endpoint_id
    if endpoint and not endpoint.startswith("vpce-"):
        return Match.UNKNOWN, "request_made_through_aws_service"
    if endpoint in declared.vpc_endpoints:
        return Match.EXPECTED, "vpc_endpoint_in_profile"
    if address and any(address in ipaddress.ip_network(cidr) for cidr in declared.cidrs):
        return Match.EXPECTED, "source_ip_in_profile"
    if endpoint:
        return Match.UNEXPECTED, "vpc_endpoint_not_in_profile"
    if address is None:
        return Match.UNKNOWN, "source_ip_not_usable"
    if not address.is_global and not declared.cidrs:
        return Match.UNKNOWN, "vpc_endpoint_not_recorded"
    return Match.UNEXPECTED, "source_ip_not_in_profile"


def _user_agent(event: EventContext, declared: DeclaredContext | None) -> Match:
    if declared is None or not declared.user_agents:
        return Match.NOT_DECLARED
    if not event.user_agent:
        return Match.UNKNOWN
    found = any(glob_match(pattern, event.user_agent) for pattern in declared.user_agents)
    return Match.EXPECTED if found else Match.UNEXPECTED
