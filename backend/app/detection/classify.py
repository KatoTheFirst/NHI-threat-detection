"""Phân loại cảnh báo theo điều kiện. Hàm thuần, không có điểm số hay trọng số.

Sơ đồ, bảng quyết định và pseudocode nằm trong docs/DETECTION.md.
"""

from collections.abc import Collection
from enum import StrEnum

from app.db.models import AlertPriority, Classification, Confidence

# Khía cạnh mà một tín hiệu nói tới. Hai tín hiệu cùng khía cạnh thường có chung nguyên nhân,
# ví dụ ActionOutsideBusinessScope và NewAPI trên cùng một thao tác, nên chỉ được tính một lần.


class Aspect(StrEnum):
    OPERATION = "operation"  # làm gì, trên tài nguyên nào
    ORIGIN = "origin"  # từ đâu
    CLIENT = "client"  # bằng công cụ nào
    VOLUME = "volume"  # bao nhiêu
    PERMISSION_CHANGE = "permission_change"  # quyền của role vừa bị đổi


SCOPE_RULES = frozenset({"ActionOutsideBusinessScope", "ResourceOutsideBusinessScope"})
DECLARED_CONTEXT_RULES = frozenset({"UnexpectedNetworkContext", "UnmappedWorkload"})
FREQUENCY_RULE = "UnusualRequestFrequency"
CONFIGURATION_RULE = "ExcessiveDeclaredPermission"

ASPECTS = {
    "ActionOutsideBusinessScope": Aspect.OPERATION,
    "ResourceOutsideBusinessScope": Aspect.OPERATION,
    "NewAPI": Aspect.OPERATION,
    "NewResource": Aspect.OPERATION,
    "UnexpectedNetworkContext": Aspect.ORIGIN,
    "UnmappedWorkload": Aspect.ORIGIN,
    "NewSource": Aspect.ORIGIN,
    "NewClient": Aspect.CLIENT,
    FREQUENCY_RULE: Aspect.VOLUME,
}

# Đủ để củng cố một vi phạm phạm vi. CLIENT không nằm ở đây vì user agent do phía gọi tự khai.
CORROBORATING = frozenset({Aspect.ORIGIN, Aspect.VOLUME, Aspect.PERMISSION_CHANGE})

WRITE_ACTIONS = frozenset({"s3:PutObject", "s3:DeleteObject", "s3:DeleteObjectVersion"})


class Facet(StrEnum):
    """Bản chất của một nhóm sự kiện, quyết định bởi chính các sự kiện đó.

    Facet nằm trong khóa của cảnh báo. Tương quan chỉ nâng phân loại, không đổi facet, nên cảnh
    báo giữ nguyên danh tính và lịch sử xử lý.
    """

    SCOPE = "scope"
    ATTEMPT = "attempt"
    CONTEXT = "context"
    BEHAVIOR = "behavior"
    CONFIGURATION = "configuration"
    INSUFFICIENT = "insufficient"


BASE_CLASS = {
    Facet.SCOPE: Classification.BUSINESS_SCOPE_VIOLATION,
    Facet.ATTEMPT: Classification.ATTEMPTED_SCOPE_VIOLATION,
    Facet.CONTEXT: Classification.CONTEXT_MISMATCH,
    Facet.BEHAVIOR: Classification.BEHAVIORAL_ANOMALY,
    Facet.CONFIGURATION: Classification.CONFIGURATION_EXPOSURE,
    Facet.INSUFFICIENT: Classification.INSUFFICIENT_EVIDENCE,
}


def event_facet(rules: Collection[str], outcome: str) -> Facet | None:
    """Facet duy nhất của một sự kiện từ các quy tắc đã khớp. None nếu không có gì để báo.

    Vi phạm phạm vi mà không rõ kết quả thì chưa đủ căn cứ để nói là thành công hay bị chặn.
    """
    if SCOPE_RULES & set(rules):
        if outcome == "succeeded":
            return Facet.SCOPE
        return Facet.ATTEMPT if outcome in ("denied", "failed") else Facet.INSUFFICIENT
    if DECLARED_CONTEXT_RULES & set(rules):
        return Facet.CONTEXT
    return Facet.BEHAVIOR if rules else None


def aspects_of(rules: Collection[str]) -> set[Aspect]:
    return {ASPECTS[rule] for rule in rules if rule in ASPECTS}


def classify(
    facet: Facet,
    group_rules: Collection[str],
    group_aspects: Collection[Aspect],
    any_success: bool,
) -> tuple[Classification, str]:
    """group_*: mọi tín hiệu của các sự kiện cùng phiên, cùng cửa sổ. Trả (loại, mã lý do)."""
    others = set(group_aspects)
    if facet is Facet.SCOPE and others & CORROBORATING:
        return Classification.SUSPECTED_NHI_ABUSE, "scope_violation_with_independent_sign"
    if (
        facet is Facet.CONTEXT
        and any_success
        and DECLARED_CONTEXT_RULES & set(group_rules)
        and len(others - {Aspect.ORIGIN}) >= 2
    ):
        # Credential có thể bị dùng ở nơi khác mà vẫn chỉ làm việc trong phạm vi được duyệt.
        return Classification.SUSPECTED_NHI_ABUSE, "context_mismatch_with_behavior_change"
    return BASE_CLASS[facet], f"facet_{facet.value}"


def prioritize(
    classification: Classification,
    actions: Collection[str],
    aspects: Collection[Aspect],
    rules: Collection[str],
    excess_used: bool = False,
) -> tuple[AlertPriority, str]:
    """Thứ tự nên xem xét. Không phải xác suất bị tấn công."""
    writes = bool(WRITE_ACTIONS & set(actions))
    match classification:
        case Classification.SUSPECTED_NHI_ABUSE:
            if writes:
                return AlertPriority.CRITICAL, "suspected_with_write"
            return AlertPriority.HIGH, "suspected_without_write"
        case Classification.BUSINESS_SCOPE_VIOLATION:
            if writes:
                return AlertPriority.HIGH, "violation_with_write"
            return AlertPriority.MEDIUM, "violation_without_write"
        case Classification.CONTEXT_MISMATCH:
            if "UnmappedWorkload" in rules:
                return AlertPriority.MEDIUM, "unapproved_workload"
            return AlertPriority.LOW, "network_only"
        case Classification.BEHAVIORAL_ANOMALY:
            if len(set(aspects)) >= 2:
                return AlertPriority.MEDIUM, "several_aspects_changed"
            return AlertPriority.LOW, "one_aspect_changed"
        case Classification.CONFIGURATION_EXPOSURE:
            if excess_used:
                return AlertPriority.MEDIUM, "excess_permission_used"
            return AlertPriority.LOW, "excess_not_observed_in_use"
        case Classification.ATTEMPTED_SCOPE_VIOLATION:
            return AlertPriority.LOW, "request_did_not_succeed"
        case _:
            return AlertPriority.INFO, "cannot_conclude"


_ORDER = {None: 0, Confidence.LOW: 1, Confidence.MEDIUM: 2, Confidence.HIGH: 3}


def strongest(values: Collection[Confidence | None]) -> Confidence | None:
    return max(values, key=_ORDER.__getitem__, default=None)


def alert_confidence(
    classification: Classification,
    own: Collection[Confidence | None],
    corroborating: Collection[Confidence | None],
) -> Confidence | None:
    """Độ chắc chắn của nhận định. Nghi ngờ lạm dụng không bao giờ là high.

    Nghi ngờ dựa trên phần yếu hơn: một vi phạm rõ ràng cộng một dấu hiệu yếu vẫn là yếu.
    """
    if classification is Classification.INSUFFICIENT_EVIDENCE:
        return None
    if classification is not Classification.SUSPECTED_NHI_ABUSE:
        return strongest(own)
    weakest = min(strongest(own), strongest(corroborating), key=_ORDER.__getitem__)
    return min(weakest or Confidence.LOW, Confidence.MEDIUM, key=_ORDER.__getitem__)


TITLES = {
    Classification.SUSPECTED_NHI_ABUSE: "Nghi ngờ lạm dụng danh tính",
    Classification.BUSINESS_SCOPE_VIOLATION: "Thao tác thành công ngoài phạm vi nghiệp vụ",
    Classification.ATTEMPTED_SCOPE_VIOLATION: "Yêu cầu ngoài phạm vi nghiệp vụ không thành công",
    Classification.CONTEXT_MISMATCH: "Ngữ cảnh sử dụng không khớp hồ sơ",
    Classification.BEHAVIORAL_ANOMALY: "Hành vi khác với baseline",
    Classification.CONFIGURATION_EXPOSURE: "Quyền khai báo vượt phạm vi nghiệp vụ",
    Classification.INSUFFICIENT_EVIDENCE: "Chưa đủ dữ liệu để kết luận",
}

EXPLANATIONS = {
    "scope_violation_with_independent_sign": "Có thao tác thành công ngoài phạm vi đã duyệt, và "
    "trong cùng phiên có ít nhất một dấu hiệu độc lập về nguồn, khối lượng hoặc thay đổi quyền.",
    "context_mismatch_with_behavior_change": "Nguồn hoặc workload không khớp hồ sơ đã duyệt, và "
    "trong cùng phiên có ít nhất hai khía cạnh hành vi khác thay đổi.",
    "facet_scope": "AWS đã cho phép thao tác nằm ngoài phạm vi nghiệp vụ đã duyệt.",
    "facet_attempt": "Yêu cầu nằm ngoài phạm vi nhưng AWS từ chối hoặc trả lỗi.",
    "facet_context": "Nguồn mạng hoặc workload không khớp hồ sơ đã duyệt.",
    "facet_behavior": "Hành vi khác với baseline đã duyệt, chưa thấy vượt phạm vi nghiệp vụ.",
    "facet_configuration": "Policy khai báo quyền rộng hơn hồ sơ. Đây là cấu hình, không phải "
    "hành vi.",
    "facet_insufficient": "Thiếu dữ liệu cho một hoặc nhiều phép kiểm tra.",
    "suspected_with_write": "Nghi ngờ lạm dụng có thao tác ghi hoặc xóa.",
    "suspected_without_write": "Nghi ngờ lạm dụng chỉ có thao tác đọc.",
    "violation_with_write": "Vi phạm phạm vi có thao tác ghi hoặc xóa.",
    "violation_without_write": "Vi phạm phạm vi chỉ có thao tác đọc hoặc liệt kê.",
    "unapproved_workload": "Credential được cấp cho workload ngoài hồ sơ.",
    "network_only": "Chỉ có nguồn mạng không khớp.",
    "several_aspects_changed": "Nhiều khía cạnh hành vi cùng thay đổi.",
    "one_aspect_changed": "Chỉ một khía cạnh hành vi thay đổi.",
    "excess_permission_used": "Đã thấy thao tác thành công ngoài phạm vi của cùng danh tính.",
    "excess_not_observed_in_use": "Chưa thấy quyền dư thừa được sử dụng trong log đã thu thập.",
    "request_did_not_succeed": "Yêu cầu không thành công.",
    "cannot_conclude": "Chưa đủ dữ liệu để xếp ưu tiên.",
}

# Khuyến nghị cho con người. Hệ thống không thực thi bước nào.
RECOMMENDATIONS = {
    Classification.SUSPECTED_NHI_ABUSE: (
        "Xác minh với chủ workload xem các thao tác có được chủ ý thực hiện hay không.",
        "Đối chiếu các sự kiện liên quan trong cùng phiên và nơi credential được cấp.",
        "Nếu xác nhận lạm dụng, người có thẩm quyền cân nhắc thu hồi phiên của role và cô lập "
        "workload theo quy trình ứng phó sự cố.",
    ),
    Classification.BUSINESS_SCOPE_VIOLATION: (
        "Hỏi chủ nghiệp vụ xem thao tác có hợp lệ hay không.",
        "Nếu hợp lệ, tạo phiên bản hồ sơ nghiệp vụ mới và duyệt. Nếu không, xem lại policy của "
        "role và kiểm tra dữ liệu bị ảnh hưởng.",
    ),
    Classification.ATTEMPTED_SCOPE_VIOLATION: (
        "Kiểm tra cấu hình ứng dụng, vì lỗi cấu hình thường tạo yêu cầu bị từ chối lặp lại.",
        "Theo dõi xem sau đó có thao tác tương tự thành công hay không.",
    ),
    Classification.CONTEXT_MISMATCH: (
        "Kiểm tra thay đổi hạ tầng gần đây như NAT, VPC endpoint hoặc instance mới.",
        "Cập nhật hồ sơ nếu thay đổi là hợp lệ.",
    ),
    Classification.BEHAVIORAL_ANOMALY: (
        "Đối chiếu với lịch triển khai và thay đổi phần mềm.",
        "Nếu là thay đổi hợp lệ, dựng phiên bản baseline mới và ghi lý do.",
    ),
    Classification.CONFIGURATION_EXPOSURE: (
        "Xem các quyền dư thừa trong bằng chứng và cân nhắc thu hẹp policy.",
        "Kiểm thử thay đổi policy ngoài hệ thống này trước khi áp dụng.",
    ),
    Classification.INSUFFICIENT_EVIDENCE: (
        "Bổ sung phần thiếu nêu trong bằng chứng: hồ sơ, baseline, policy hoặc nguồn log.",
        "Không coi việc thiếu dữ liệu là bằng chứng an toàn hay bằng chứng tấn công.",
    ),
}
