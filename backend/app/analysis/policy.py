"""Đọc IAM policy cho một nhóm action S3. Hàm thuần, không truy cập database.

Kết quả chỉ nói về quyền KHAI BÁO trong policy gắn với role và permissions boundary. Nó không phải
quyền hiệu lực: SCP, RCP, resource-based policy và session policy không được thu thập.
Mỗi phép so khớp trả True, False hoặc None. None nghĩa là không đủ căn cứ.
"""

import ipaddress
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.db.models import PolicyType

OBJECT_ACTIONS = (
    "s3:GetObject",
    "s3:GetObjectVersion",
    "s3:PutObject",
    "s3:DeleteObject",
    "s3:DeleteObjectVersion",
)
BUCKET_ACTIONS = ("s3:ListBucket",)
SUPPORTED_ACTIONS = OBJECT_ACTIONS + BUCKET_ACTIONS

UNEVALUATED_LAYERS = ("scp", "rcp", "resource_policy", "session_policy")

# Với action S3, "*" và "arn:aws:s3:::*" chỉ cùng một tập tài nguyên.
_ALL_S3 = re.compile(r"\*|arn:(?:\*|aws[a-z-]*):s3:::\*")

Tri = bool | None


class Decision(StrEnum):
    DECLARED_ALLOW = "declared_allow"
    DECLARED_DENY = "declared_deny"
    NOT_DECLARED = "not_declared"
    UNKNOWN = "unknown"


class _Missing:
    """Khóa điều kiện chắc chắn không có trong yêu cầu, khác với khóa chưa biết."""


MISSING = _Missing()


@dataclass(frozen=True)
class PolicyDocument:
    policy_type: PolicyType
    name: str
    document: dict[str, Any] | None
    arn: str | None = None
    version: str | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class Statement:
    policy: PolicyDocument
    index: int
    effect: str
    body: Mapping[str, Any]
    problem: str | None = None  # lý do câu lệnh không phân tích được

    @property
    def ref(self) -> dict[str, Any]:
        return {
            "policy": self.policy.name,
            "policy_type": self.policy.policy_type.value,
            "policy_version": self.policy.version,
            "sid": self.body.get("Sid"),
            "index": self.index,
        }


@dataclass(frozen=True)
class DeclaredDecision:
    decision: Decision
    reasons: tuple[str, ...] = ()
    statements: tuple[dict[str, Any], ...] = ()


def tri_all(values: Iterable[Tri]) -> Tri:
    result: Tri = True
    for value in values:
        if value is False:
            return False
        if value is None:
            result = None
    return result


def tri_any(values: Iterable[Tri]) -> Tri:
    result: Tri = False
    for value in values:
        if value is True:
            return True
        if value is None:
            result = None
    return result


def tri_not(value: Tri) -> Tri:
    return None if value is None else not value


def glob_match(pattern: str, text: str) -> bool:
    """So khớp * và ? bằng hai con trỏ, tránh backtracking của biểu thức chính quy."""
    p = t = 0
    star, mark = -1, 0
    while t < len(text):
        if p < len(pattern) and pattern[p] == "*":
            star, mark = p, t
            p += 1
        elif p < len(pattern) and pattern[p] in ("?", text[t]):
            p += 1
            t += 1
        elif star >= 0:
            mark += 1
            p, t = star + 1, mark
        else:
            return False
    return all(char == "*" for char in pattern[p:])


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _strings(value: Any) -> list[str] | None:
    items = _as_list(value)
    return items if items and all(isinstance(item, str) for item in items) else None


_KNOWN_ELEMENTS = {
    "Sid", "Effect", "Action", "NotAction", "Resource", "NotResource", "Condition",
}  # fmt: skip


def _problem(body: Any) -> str | None:
    if not isinstance(body, dict) or body.get("Effect") not in ("Allow", "Deny"):
        return "malformed_statement"
    if set(body) - _KNOWN_ELEMENTS:
        return "unsupported_element"
    for one, other in (("Action", "NotAction"), ("Resource", "NotResource")):
        if (one in body) == (other in body) or _strings(body.get(one, body.get(other))) is None:
            return "malformed_statement"
    if not isinstance(body.get("Condition", {}), dict):
        return "malformed_statement"
    return None


def statements(policies: Iterable[PolicyDocument]) -> Iterator[Statement]:
    """Mọi câu lệnh, kể cả câu lệnh hỏng, để nơi gọi ghi nhận Unknown thay vì bỏ qua."""
    for policy in policies:
        if policy.policy_type is PolicyType.TRUST:
            continue  # trust policy quy định ai được assume role, không cấp quyền S3
        if policy.document is None:
            yield Statement(policy, 0, "Unknown", {}, "document_not_readable")
            continue
        for index, body in enumerate(_as_list(policy.document.get("Statement", []))):
            problem = _problem(body)
            usable = body if isinstance(body, dict) else {}
            effect = usable.get("Effect") if problem != "malformed_statement" else "Unknown"
            yield Statement(policy, index, effect or "Unknown", usable, problem)


# So khớp một yêu cầu cụ thể


def match_action(statement: Statement, action: str) -> bool:
    """Tên action không phân biệt hoa thường."""
    patterns = statement.body.get("Action", statement.body.get("NotAction"))
    found = any(glob_match(p.lower(), action.lower()) for p in _as_list(patterns))
    return found if "Action" in statement.body else not found


def match_arn(pattern: str, arn: str) -> Tri:
    """So từng đoạn ARN, phân biệt hoa thường. Biến policy chưa được hỗ trợ."""
    if pattern == "*":
        return True
    if "${" in pattern:
        return None
    wanted, actual = pattern.split(":", 5), arn.split(":", 5)
    if len(wanted) < 6:
        # Dấu * cuối một đoạn được phép khớp vượt qua dấu hai chấm.
        return glob_match(pattern, arn) if pattern.endswith("*") else False
    return len(actual) == 6 and all(map(glob_match, wanted, actual))


def match_resource(statement: Statement, arn: str) -> Tri:
    patterns = _as_list(statement.body.get("Resource", statement.body.get("NotResource")))
    found = tri_any(match_arn(pattern, arn) for pattern in patterns)
    return found if "Resource" in statement.body else tri_not(found)


def _match_ip(value: str, pattern: str) -> Tri:
    try:
        address, network = ipaddress.ip_address(value), ipaddress.ip_network(pattern, strict=False)
    except ValueError:
        return None
    return address in network


def _match_string(value: str, pattern: str) -> Tri:
    return None if "${" in pattern else value == pattern


def _match_like(value: str, pattern: str) -> Tri:
    return None if "${" in pattern else glob_match(pattern, value)


# Tên operator -> (hàm so một giá trị, có phủ định hay không)
_OPERATORS = {
    "StringEquals": (_match_string, False),
    "StringNotEquals": (_match_string, True),
    "StringLike": (_match_like, False),
    "StringNotLike": (_match_like, True),
    "ArnEquals": (lambda value, pattern: match_arn(pattern, value), False),
    "ArnLike": (lambda value, pattern: match_arn(pattern, value), False),
    "ArnNotEquals": (lambda value, pattern: match_arn(pattern, value), True),
    "ArnNotLike": (lambda value, pattern: match_arn(pattern, value), True),
    "IpAddress": (_match_ip, False),
    "NotIpAddress": (_match_ip, True),
}


def match_conditions(statement: Statement, context: Mapping[str, Any]) -> Tri:
    """context: khóa viết thường -> giá trị, hoặc MISSING. Khóa không có mặt là chưa biết."""

    def one(operator: str, key: str, expected: Any) -> Tri:
        base = operator.removesuffix("IfExists")
        values = _strings(expected)
        if base not in _OPERATORS or values is None:
            return None
        compare, negated = _OPERATORS[base]
        actual = context.get(key.lower())
        if actual is None:
            return None
        if actual is MISSING:
            return negated or operator != base
        found = tri_any(compare(actual, value) for value in values)
        return tri_not(found) if negated else found

    checks: list[Tri] = []
    for operator, block in statement.body.get("Condition", {}).items():
        if not isinstance(block, dict):
            return None
        checks.extend(one(operator, key, expected) for key, expected in block.items())
    return tri_all(checks)


def evaluate(
    policies: Iterable[PolicyDocument],
    action: str,
    resource_arn: str,
    context: Mapping[str, Any] | None = None,
) -> DeclaredDecision:
    """Đánh giá phần khai báo cho một action trên một ARN cụ thể."""
    if action not in SUPPORTED_ACTIONS:
        return DeclaredDecision(Decision.UNKNOWN, ("unsupported_action",))
    policies = list(policies)
    reasons: set[str] = set()
    refs: dict[str, list[dict]] = {"Allow": [], "Deny": []}
    denied: list[Tri] = []
    allowed: dict[bool, list[Tri]] = {False: [], True: []}  # khóa: thuộc boundary hay không

    for statement in statements(policies):
        boundary = statement.policy.policy_type is PolicyType.PERMISSIONS_BOUNDARY
        if statement.problem:
            reasons.add(statement.problem)
            result: Tri = None
        else:
            result = tri_all(
                (match_action(statement, action), match_resource(statement, resource_arn))
            )
            if result is not False:
                conditions = match_conditions(statement, context or {})
                if conditions is None:
                    reasons.add("condition_not_evaluated")
                if result is None:
                    reasons.add("policy_variable")
                result = tri_all((result, conditions))
        if result is not False and statement.effect in refs:
            refs[statement.effect].append(statement.ref)
        if statement.effect != "Allow":
            denied.append(result)
        if statement.effect != "Deny":
            allowed[boundary].append(result)

    deny, allow = tri_any(denied), tri_any(allowed[False])
    if any(p.policy_type is PolicyType.PERMISSIONS_BOUNDARY for p in policies):
        within = tri_any(allowed[True])
        if within is False and allow is not False:
            reasons.add("outside_permissions_boundary")
        allow = tri_all((allow, within))

    if deny is True:
        return DeclaredDecision(Decision.DECLARED_DENY, ("explicit_deny",), tuple(refs["Deny"]))
    if allow is False:
        kept = reasons & {"outside_permissions_boundary"}
        return DeclaredDecision(Decision.NOT_DECLARED, tuple(kept) or ("no_matching_allow",))
    if allow is None or deny is None:
        return DeclaredDecision(
            Decision.UNKNOWN, tuple(sorted(reasons)), tuple(refs["Allow"] + refs["Deny"])
        )
    return DeclaredDecision(Decision.DECLARED_ALLOW, ("matching_allow",), tuple(refs["Allow"]))


# So khớp cả vùng tài nguyên, dùng khi không có yêu cầu cụ thể


@dataclass(frozen=True)
class Grant:
    """Vùng tài nguyên mà policy khai báo cho phép với một action."""

    action: str
    resource: str
    notes: frozenset[str] = frozenset()  # lý do vùng này chưa chắc chắn
    sources: tuple[dict[str, Any], ...] = field(default=(), compare=False)

    @property
    def certain(self) -> bool:
        return not self.notes


def _head(pattern: str) -> str:
    """Phần cố định trước ký tự đại diện đầu tiên."""
    ends = [pattern.find(char) for char in "*?" if char in pattern]
    return pattern[: min(ends)] if ends else pattern


def covers(outer: str, inner: str) -> bool:
    """True khi chắc chắn mọi ARN khớp inner đều khớp outer."""
    if outer == inner or _ALL_S3.fullmatch(outer):
        return True
    if _head(inner) == inner:
        return bool(match_arn(outer, inner))
    return _head(outer) + "*" == outer and _head(inner).startswith(outer[:-1])


def _disjoint(one: str, other: str) -> bool:
    if _head(one) == one:
        return match_arn(other, one) is False
    if _head(other) == other:
        return match_arn(one, other) is False
    first, second = _head(one), _head(other)
    return not (first.startswith(second) or second.startswith(first))


def _restrict(grant: Grant, limit: str, note: str | None = None) -> Grant | None:
    """Giao của một vùng với một mẫu. None nếu chắc chắn rỗng."""
    notes = grant.notes | ({note} if note else set())
    if "${" in limit:
        return Grant(grant.action, grant.resource, notes | {"policy_variable"}, grant.sources)
    if covers(limit, grant.resource):
        return Grant(grant.action, grant.resource, notes, grant.sources)
    if covers(grant.resource, limit):
        return Grant(grant.action, limit, notes, grant.sources)
    if _disjoint(grant.resource, limit):
        return None
    return Grant(grant.action, grant.resource, notes | {"partial_overlap"}, grant.sources)


def _can_apply(action: str, pattern: str) -> bool:
    """Object action cần ARN object, ListBucket cần ARN bucket."""
    if "${" in pattern or pattern == "*":
        return True
    resource = pattern.split(":", 5)[-1]
    if action in BUCKET_ACTIONS:
        return "/" not in resource
    return "/" in resource or "*" in resource


def _statement_grants(statement: Statement, action: str) -> Iterator[Grant]:
    notes = {"conditional"} if statement.body.get("Condition") else set()
    if "NotResource" in statement.body:
        if "*" not in _as_list(statement.body["NotResource"]):
            yield Grant(action, "*", frozenset(notes | {"not_resource"}), (statement.ref,))
        return
    for pattern in _as_list(statement.body["Resource"]):
        if _can_apply(action, pattern):
            extra = {"policy_variable"} if "${" in pattern else set()
            yield Grant(action, pattern, frozenset(notes | extra), (statement.ref,))


def declared_grants(policies: Iterable[PolicyDocument]) -> tuple[list[Grant], set[str]]:
    """Các vùng được khai báo cho phép sau khi trừ Deny và giao với boundary.

    Trả thêm tập lý do khiến danh sách có thể thiếu hoặc thừa.
    """
    policies = list(policies)
    has_boundary = any(p.policy_type is PolicyType.PERMISSIONS_BOUNDARY for p in policies)
    problems: set[str] = set()
    usable: list[Statement] = []
    for statement in statements(policies):
        if statement.problem:
            problems.add(statement.problem)
        else:
            usable.append(statement)

    grants: list[Grant] = []
    for action in SUPPORTED_ACTIONS:
        relevant = [s for s in usable if match_action(s, action)]
        identity = [
            grant
            for s in relevant
            if s.effect == "Allow" and s.policy.policy_type is not PolicyType.PERMISSIONS_BOUNDARY
            for grant in _statement_grants(s, action)
        ]
        if has_boundary:
            limits = [
                grant
                for s in relevant
                if s.effect == "Allow" and s.policy.policy_type is PolicyType.PERMISSIONS_BOUNDARY
                for grant in _statement_grants(s, action)
            ]
            unreadable = any(
                p.policy_type is PolicyType.PERMISSIONS_BOUNDARY and p.document is None
                for p in policies
            )
            identity = (
                [_with_note(grant, "boundary_not_readable") for grant in identity]
                if unreadable
                else [
                    _with_notes(part, limit.notes)
                    for grant in identity
                    for limit in limits
                    if (part := _restrict(grant, limit.resource)) is not None
                ]
            )
        for deny in (s for s in relevant if s.effect == "Deny"):
            identity = [part for grant in identity for part in _apply_deny(grant, deny)]
        grants.extend(identity)
    return list(dict.fromkeys(grants)), problems


def _with_notes(grant: Grant, notes: Iterable[str]) -> Grant:
    return Grant(grant.action, grant.resource, grant.notes | set(notes), grant.sources)


def _with_note(grant: Grant, note: str) -> Grant:
    return _with_notes(grant, (note,))


def _apply_deny(grant: Grant, deny: Statement) -> list[Grant]:
    conditional = bool(deny.body.get("Condition"))
    if "NotResource" in deny.body:  # chỉ phần nằm trong danh sách ngoại lệ còn lại
        if conditional:
            return [_with_note(grant, "deny_may_reduce")]
        parts = (_restrict(grant, p) for p in _as_list(deny.body["NotResource"]))
        return [part for part in parts if part is not None]
    for pattern in _as_list(deny.body["Resource"]):
        if "${" not in pattern and covers(pattern, grant.resource) and not conditional:
            return []
        if "${" in pattern or not _disjoint(grant.resource, pattern):
            grant = _with_note(grant, "deny_may_reduce")
    return [grant]
