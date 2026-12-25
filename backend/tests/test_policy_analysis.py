import time

import pytest

from app.analysis.policy import (
    MISSING,
    Decision,
    PolicyDocument,
    covers,
    declared_grants,
    evaluate,
    glob_match,
    match_arn,
)
from app.analysis.scope import Scope, excess_grants
from app.db.models import PolicyType

BUCKET = "arn:aws:s3:::data"
KEY = f"{BUCKET}/reports/a.txt"


def statement(effect="Allow", action="s3:GetObject", resource=f"{BUCKET}/*", **extra):
    body = {"Effect": effect, "Action": action, "Resource": resource, **extra}
    return {key: value for key, value in body.items() if value is not None}


def policy(*statements, kind=PolicyType.INLINE, name="p"):
    return PolicyDocument(kind, name, {"Version": "2012-10-17", "Statement": list(statements)})


def boundary(*statements):
    return policy(*statements, kind=PolicyType.PERMISSIONS_BOUNDARY, name="boundary")


def decide(*policies, action="s3:GetObject", resource=KEY, context=None):
    return evaluate(policies, action, resource, context).decision


ALLOW, DENY = Decision.DECLARED_ALLOW, Decision.DECLARED_DENY
NONE, UNKNOWN = Decision.NOT_DECLARED, Decision.UNKNOWN


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, ALLOW),
        ({"action": "S3:getobject"}, ALLOW),  # action không phân biệt hoa thường
        ({"action": "s3:*"}, ALLOW),
        ({"action": "*"}, ALLOW),
        ({"action": "s3:Get*"}, ALLOW),
        ({"action": "s3:GetObjec?"}, ALLOW),
        ({"action": "s3:GetObjectVersion"}, NONE),
        ({"action": ["s3:PutObject", "s3:DeleteObject"]}, NONE),
        ({"action": None, "NotAction": "s3:PutObject"}, ALLOW),
        ({"action": None, "NotAction": "s3:Get*"}, NONE),
        ({"resource": "*"}, ALLOW),
        ({"resource": "arn:aws:s3:::*"}, ALLOW),
        ({"resource": "arn:aws:s3*"}, ALLOW),
        ({"resource": BUCKET}, NONE),
        ({"resource": f"{BUCKET}/Reports/*"}, NONE),  # ARN phân biệt hoa thường
        ({"resource": f"{BUCKET}/report?/*.txt"}, ALLOW),
        ({"resource": "arn:aws-cn:s3:::data/*"}, NONE),
        ({"resource": None, "NotResource": f"{BUCKET}/secret/*"}, ALLOW),
        ({"resource": None, "NotResource": f"{BUCKET}/reports/*"}, NONE),
        ({"resource": f"{BUCKET}/${{aws:userid}}/*"}, UNKNOWN),
    ],
)
def test_statement_matching(changes, expected):
    assert decide(policy(statement(**changes))) is expected


def test_explicit_deny_wins_from_any_policy():
    allow = policy(statement(action="*", resource="*"))
    deny = statement("Deny", "s3:*", f"{BUCKET}/reports/*")
    assert decide(allow, policy(deny)) is DENY
    assert decide(allow, boundary(statement(action="*", resource="*"), deny)) is DENY
    assert decide(allow, policy(deny), resource=f"{BUCKET}/other") is ALLOW


def test_boundary_limits_but_does_not_grant():
    wide = policy(statement(action="s3:*", resource="*"))
    assert decide(wide, boundary(statement())) is ALLOW
    assert decide(wide, boundary(statement(action="s3:PutObject"))) is NONE
    assert decide(boundary(statement())) is NONE


@pytest.mark.parametrize("kind", [PolicyType.INLINE, PolicyType.PERMISSIONS_BOUNDARY])
def test_unreadable_policy_is_unknown_even_with_another_allow(kind):
    assert decide(policy(statement()), PolicyDocument(kind, "x", None)) is UNKNOWN


def test_trust_policy_does_not_grant_s3():
    trust = policy(statement(), kind=PolicyType.TRUST)
    assert decide(trust) is NONE


@pytest.mark.parametrize(
    "body",
    [
        "x",
        {"Effect": "Allow", "Resource": "*"},
        {"Effect": "Maybe", "Action": "*", "Resource": "*"},
        {"Effect": "Allow", "Action": 1, "Resource": "*"},
        {"Effect": "Allow", "Action": "*", "Resource": "*", "Principal": "*"},
    ],
)
def test_malformed_or_unsupported_statement_is_unknown(body):
    assert decide(policy(statement(), body)) is UNKNOWN or decide(policy(body)) is UNKNOWN


def test_action_outside_supported_set_is_unknown():
    assert decide(policy(statement(action="*")), action="s3:PutObjectAcl") is UNKNOWN


IP = {"IpAddress": {"aws:SourceIp": "192.0.2.0/24"}}
NOT_IP = {"NotIpAddress": {"aws:SourceIp": "192.0.2.0/24"}}
VPCE = {"StringEquals": {"aws:SourceVpce": ["vpce-1", "vpce-2"]}}


@pytest.mark.parametrize(
    ("condition", "context", "expected"),
    [
        (IP, {"aws:sourceip": "192.0.2.9"}, ALLOW),
        (IP, {"aws:sourceip": "198.51.100.1"}, NONE),
        (IP, {}, UNKNOWN),  # chưa biết khác với không có
        (IP, {"aws:sourceip": MISSING}, NONE),
        ({"IpAddressIfExists": IP["IpAddress"]}, {"aws:sourceip": MISSING}, ALLOW),
        (NOT_IP, {"aws:sourceip": MISSING}, ALLOW),
        (NOT_IP, {"aws:sourceip": "192.0.2.9"}, NONE),
        (VPCE, {"aws:sourcevpce": "vpce-2"}, ALLOW),
        ({**VPCE, **IP}, {"aws:sourcevpce": "vpce-2", "aws:sourceip": "198.51.100.1"}, NONE),
        ({**VPCE, **IP}, {"aws:sourcevpce": "vpce-2"}, UNKNOWN),
        (
            {"StringLike": {"aws:PrincipalArn": "*:role/r*"}},
            {"aws:principalarn": "a:role/r1"},
            ALLOW,
        ),
        ({"DateLessThan": {"aws:CurrentTime": "2030-01-01T00:00:00Z"}}, {}, UNKNOWN),
        ({"ForAllValues:StringEquals": {"aws:TagKeys": "x"}}, {}, UNKNOWN),
        ({"IpAddress": {"aws:SourceIp": "bad"}}, {"aws:sourceip": "192.0.2.9"}, UNKNOWN),
    ],
)
def test_conditions(condition, context, expected):
    assert decide(policy(statement(Condition=condition)), context=context) is expected


def test_conditional_deny_makes_an_allow_unknown():
    deny = statement("Deny", Condition={"Bool": {"aws:SecureTransport": "false"}})
    result = evaluate([policy(statement(), deny)], "s3:GetObject", KEY)
    assert result.decision is UNKNOWN
    assert "condition_not_evaluated" in result.reasons


def test_glob_is_linear_enough_for_hostile_patterns():
    started = time.perf_counter()
    assert not glob_match("*a" * 200 + "b", "a" * 5000)
    assert time.perf_counter() - started < 5
    assert glob_match("a*b?c", "axxbbyc")
    assert match_arn("arn:aws:s3:::b/[x]", "arn:aws:s3:::b/x") is False


@pytest.mark.parametrize(
    ("outer", "inner", "expected"),
    [
        ("*", KEY, True),
        ("arn:aws:s3:::*", "*", True),
        (f"{BUCKET}/*", f"{BUCKET}/reports/*", True),
        (f"{BUCKET}/reports/*", f"{BUCKET}/*", False),
        (f"{BUCKET}/reports/*", f"{BUCKET}/reports*", False),
        (f"{BUCKET}/reports/*", KEY, True),
        (f"{BUCKET}/*/a", f"{BUCKET}/x*", False),
    ],
)
def test_covers(outer, inner, expected):
    assert covers(outer, inner) is expected


READ_REPORTS = Scope("s3:GetObject", "data", "reports/")


def excess(*policies, scopes=(READ_REPORTS,)):
    grants, problems = declared_grants(policies)
    found = excess_grants(grants, list(scopes), "aws")
    return {(g.action, g.resource, g.certain) for g in found}, problems


def test_grant_inside_scope_is_not_excess():
    assert excess(policy(statement(resource=f"{BUCKET}/reports/2026/*"))) == (set(), set())
    assert excess(policy(statement(resource="arn:*:s3:::data/reports/*")))[0] == set()


def test_wildcards_are_excess():
    found, _ = excess(policy(statement(action="s3:*", resource="*")))
    assert ("s3:GetObject", "*", True) in found
    assert {action for action, _, _ in found} >= {"s3:DeleteObject", "s3:ListBucket"}


def test_bucket_arn_grants_only_bucket_actions():
    found, _ = excess(policy(statement(action="s3:*", resource=BUCKET)))
    assert found == {("s3:ListBucket", BUCKET, True)}


def test_deny_and_boundary_reduce_excess():
    wide = policy(statement(resource=f"{BUCKET}/*"))
    everything_else = statement("Deny", resource=None, NotResource=f"{BUCKET}/reports/*")
    assert excess(wide, policy(statement("Deny", "s3:*", "*")))[0] == set()
    assert excess(wide, policy(everything_else))[0] == set()
    assert excess(wide, boundary(statement(resource=f"{BUCKET}/reports/*")))[0] == set()
    # Deny một phần không xóa hết phần dư, nên vẫn báo nhưng không chắc chắn.
    partial = policy(statement("Deny", resource=f"{BUCKET}/secret/*"))
    assert excess(wide, partial)[0] == {("s3:GetObject", f"{BUCKET}/*", False)}


def test_conditional_or_unreadable_policy_is_not_reported_as_certain():
    conditional = policy(statement(resource="*", Condition=IP))
    assert excess(conditional)[0] == {("s3:GetObject", "*", False)}
    _, problems = excess(PolicyDocument(PolicyType.MANAGED, "x", None))
    assert problems == {"document_not_readable"}
