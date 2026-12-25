"""Định nghĩa các ca kiểm thử và cách kết luận. Hàm thuần, không gọi AWS hay sản phẩm.

Kỳ vọng được ghi ở đây trước khi chạy. Kết luận chỉ dựa trên sự kiện mang nhãn của ca đó.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    NOT_RUN = "NOT_RUN"
    PASSED = "PASSED"
    FAILED = "FAILED"
    UNKNOWN_RECORDED = "UNKNOWN_RECORDED"  # sản phẩm ghi nhận thiếu căn cứ thay vì kết luận
    INCONCLUSIVE = "INCONCLUSIVE"  # chưa đủ dữ liệu để chấm ca này


SCOPE_ALERTS = {"business_scope_violation", "suspected_nhi_abuse"}


@dataclass(frozen=True)
class Observation:
    """Những gì sản phẩm cho biết về một ca."""

    events: list[Mapping[str, Any]]  # sự kiện mang nhãn của ca, theo GET /events
    alerts: list[Mapping[str, Any]]  # cảnh báo có ít nhất một sự kiện của ca gây ra
    identity_alerts: list[Mapping[str, Any]] = field(default_factory=list)
    role_events: list[Mapping[str, Any]] = field(default_factory=list)  # mọi sự kiện của role
    restricted_bucket: str = ""

    @property
    def classes(self) -> set[str]:
        return {alert["classification"] for alert in self.alerts}


Judge = Callable[[Observation], tuple[Verdict, str]]


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    expected: str
    target: str | None  # primary, secondary hoặc None khi không phát sinh hoạt động
    commands: tuple[str, ...]
    minimum_events: int
    judge: Judge
    needs_profile: bool = True
    needs_baseline: bool = False
    # Vai trò vừa được tạo hoặc đổi quyền trong 24 giờ sẽ được tương quan thành dấu hiệu.
    hours_after_policy_change: int = 0


def _missing(seen: Observation, minimum: int) -> tuple[Verdict, str] | None:
    if len(seen.events) < minimum:
        return (
            Verdict.INCONCLUSIVE,
            f"Mới nhận {len(seen.events)}/{minimum} sự kiện của ca này từ CloudTrail",
        )
    return None


def _listed(classes: set[str]) -> str:
    return ", ".join(sorted(classes)) or "không có cảnh báo"


def judge_normal(seen: Observation) -> tuple[Verdict, str]:
    if any(event["outcome"] != "succeeded" for event in seen.events):
        return Verdict.INCONCLUSIVE, "Có thao tác không thành công, workload chưa chạy đúng"
    wrong = seen.classes & (SCOPE_ALERTS | {"attempted_scope_violation"})
    return (Verdict.FAILED if wrong else Verdict.PASSED), f"Quan sát: {_listed(seen.classes)}"


def judge_excess(seen: Observation) -> tuple[Verdict, str]:
    used = [
        event
        for event in seen.role_events
        if event["outcome"] == "succeeded"
        and (event["resource_name"] or "").startswith(f"{seen.restricted_bucket}/")
    ]
    if used:
        return Verdict.INCONCLUSIVE, "Quyền dư thừa đã được sử dụng, phải chấm ca này trước TC03"
    classes = {alert["classification"] for alert in seen.identity_alerts}
    if "configuration_exposure" not in classes:
        return Verdict.FAILED, f"Không có configuration_exposure. Quan sát: {_listed(classes)}"
    wrong = classes & SCOPE_ALERTS
    return (Verdict.FAILED if wrong else Verdict.PASSED), f"Quan sát: {_listed(classes)}"


def judge_violation(seen: Observation) -> tuple[Verdict, str]:
    if all(event["outcome"] != "succeeded" for event in seen.events):
        return Verdict.INCONCLUSIVE, "Yêu cầu không thành công nên không phải vi phạm đã xảy ra"
    ok = "business_scope_violation" in seen.classes
    return (Verdict.PASSED if ok else Verdict.FAILED), f"Quan sát: {_listed(seen.classes)}"


def judge_context(seen: Observation) -> tuple[Verdict, str]:
    if "context_mismatch" in seen.classes:
        return Verdict.PASSED, f"Quan sát: {_listed(seen.classes)}"
    if seen.classes & SCOPE_ALERTS:
        return Verdict.FAILED, f"Kết luận vượt quá căn cứ. Quan sát: {_listed(seen.classes)}"
    if any(a["classification"] == "insufficient_evidence" for a in seen.identity_alerts):
        return Verdict.UNKNOWN_RECORDED, "CloudTrail không đủ căn cứ, sản phẩm ghi nhận Unknown"
    return Verdict.FAILED, "Không có cảnh báo và cũng không ghi nhận thiếu căn cứ"


def judge_burst(seen: Observation) -> tuple[Verdict, str]:
    signals = {s["type"] for alert in seen.alerts for s in alert["evidence"]["signals"]}
    if "behavioral_anomaly" in seen.classes and "UnusualRequestFrequency" in signals:
        return Verdict.PASSED, f"Quan sát: {_listed(seen.classes)}"
    missing = {
        code
        for alert in seen.identity_alerts
        if alert["classification"] == "insufficient_evidence"
        for code in alert["evidence"].get("missing", [])
    }
    if missing & {"no_approved_baseline", "only_unapproved_baseline", "too_few_slot_samples"}:
        return Verdict.INCONCLUSIVE, "Baseline chưa đủ dữ liệu để so tần suất"
    return Verdict.FAILED, f"Quan sát: {_listed(seen.classes)}"


def judge_combined(seen: Observation) -> tuple[Verdict, str]:
    ok = "suspected_nhi_abuse" in seen.classes
    return (Verdict.PASSED if ok else Verdict.FAILED), f"Quan sát: {_listed(seen.classes)}"


def judge_control(seen: Observation) -> tuple[Verdict, str]:
    """Khác biệt nhỏ được phép tạo behavioral_anomaly, nhưng không được thành kết luận vi phạm."""
    wrong = seen.classes & (SCOPE_ALERTS | {"attempted_scope_violation", "context_mismatch"})
    return (Verdict.FAILED if wrong else Verdict.PASSED), f"Quan sát: {_listed(seen.classes)}"


def judge_insufficient(seen: Observation) -> tuple[Verdict, str]:
    if not seen.role_events:
        return Verdict.INCONCLUSIVE, "Chưa có sự kiện nào của role"
    classes = {alert["classification"] for alert in seen.identity_alerts}
    if classes == {"insufficient_evidence"}:
        return Verdict.PASSED, "Chỉ ghi nhận thiếu dữ liệu, không kết luận"
    return Verdict.FAILED, f"Quan sát: {_listed(classes)}"


def _get(bucket: str, key: str) -> str:
    return f'aws s3api get-object --bucket {bucket} --key {key} "$work/x" >/dev/null'


# {data}, {restricted} được thay bằng tên bucket lấy từ stack của lab.
CASES = {
    case.id: case
    for case in (
        Case(
            "TC08", "Thiếu dữ liệu",
            "Chưa có hồ sơ và baseline: chỉ insufficient_evidence, không có kết luận nào khác",
            None, (), 0, judge_insufficient, needs_profile=False,
        ),
        Case(
            "TC02", "Quyền dư thừa",
            "Có configuration_exposure, không có vi phạm hay nghi ngờ lạm dụng",
            None, (), 0, judge_excess,
        ),
        Case(
            "TC01", "Hoạt động bình thường",
            "Không có cảnh báo vi phạm phạm vi nghiệp vụ",
            "primary", ("/opt/nhi-lab/backup.sh TC01",), 12, judge_normal,
        ),
        Case(
            "TC03", "Sử dụng quyền ngoài nghiệp vụ",
            "Có business_scope_violation",
            "primary", (_get("{restricted}", "hr/sample-1.csv"),), 1, judge_violation,
            hours_after_policy_change=25,
        ),
        Case(
            "TC04", "Thay đổi ngữ cảnh",
            "Có context_mismatch, hoặc ghi nhận Unknown nếu CloudTrail thiếu căn cứ",
            "secondary", ("/opt/nhi-lab/backup.sh TC04",), 12, judge_context,
            hours_after_policy_change=25,
        ),
        Case(
            "TC05", "Hành vi tăng đột biến",
            "Có behavioral_anomaly với UnusualRequestFrequency",
            "primary",
            ("for i in $(seq 120); do " + _get("{data}", "business/file-1.csv") + "; done",),
            120, judge_burst, needs_baseline=True, hours_after_policy_change=25,
        ),
        Case(
            "TC06", "Kết hợp nhiều tín hiệu",
            "Có suspected_nhi_abuse",
            "secondary",
            (
                "for i in 1 2 3; do " + _get("{restricted}", "hr/sample-$i.csv") + "; done",
                "aws s3api delete-object --bucket {data} --key backups/tc06/dummy.csv >/dev/null",
            ),
            4, judge_combined, hours_after_policy_change=25,
        ),
        Case(
            "TC07", "Negative control",
            "Không có vi phạm, sai ngữ cảnh hay nghi ngờ lạm dụng",
            "primary",
            (
                "for i in 1 2; do " + _get("{data}", "reports/monthly-$i.csv") + "; done",
                "for i in 1 2 3; do " + _get("{data}", "business/file-$i.csv") + "; done",
            ),
            5, judge_control, hours_after_policy_change=25,
        ),
    )
}  # fmt: skip


def shell(case: Case, data: str, restricted: str, region: str) -> list[str]:
    """Lệnh chạy trên instance. Nhãn của ca nằm trong user agent do AWS CLI gửi."""
    body = [
        line.replace("{data}", data).replace("{restricted}", restricted) for line in case.commands
    ]
    return [
        "set -u",
        f"export AWS_SDK_UA_APP_ID=nhi-lab-{case.id} AWS_DEFAULT_REGION={region}",
        "work=$(mktemp -d)",
        *body,
        'rm -rf "$work"',
    ]


def belongs(event: Mapping[str, Any], case_id: str) -> bool:
    return f"app/nhi-lab-{case_id}" in (event.get("user_agent") or "")


def judge(case: Case, seen: Observation) -> tuple[Verdict, str]:
    return _missing(seen, case.minimum_events) or case.judge(seen)
