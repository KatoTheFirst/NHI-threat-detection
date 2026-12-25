import copy

import pytest

from app.cloudtrail.normalizer import normalize
from app.cloudtrail.redaction import hash_access_key, redact
from app.db.models import ActionStatus, EventOutcome


@pytest.fixture
def s3_event(trail_records):
    return redact(trail_records[0])


@pytest.fixture
def iam_event(trail_records):
    return redact(trail_records[1])


def test_s3_event_is_fully_mapped(s3_event):
    result = normalize(s3_event)
    object_arn = "arn:aws:s3:::synthetic-example-bucket/reports/a.txt"
    fields = result.fields
    assert fields["iam_actions"] == [{"action": "s3:GetObject", "resource_arn": object_arn}]
    assert (fields["bucket"], fields["object_key"]) == ("synthetic-example-bucket", "reports/a.txt")
    assert (fields["resource_type"], fields["resource_arn"]) == ("s3_object", object_arn)
    assert fields["event_category"] == "Data"
    assert fields["source_ip_address"] == "192.0.2.10"
    assert fields["user_agent"] == "[synthetic-agent]"
    assert fields["vpc_endpoint_id"] == "vpce-synthetic"
    assert fields["outcome"] is EventOutcome.SUCCEEDED
    assert result.issuer.arn == "arn:aws:iam::111122223333:role/lab/reader"
    assert result.issuer.aws_unique_id == "AROASYNTHETICEXAMPLE1"
    # Tên phiên giống instance ID chỉ tạo ứng viên, không tạo liên kết.
    assert result.session.candidate_instance_id == "i-00000000000000001"
    assert result.session.issued_to_instance_arn is None
    assert fields["unknown_fields"] == {"workload_id": "session_name_only"}


@pytest.mark.parametrize(
    ("name", "params", "actions"),
    [
        ("HeadObject", {}, ["s3:GetObject"]),
        ("GetObject", {"versionId": "v"}, ["s3:GetObjectVersion"]),
        ("PutObject", {}, ["s3:PutObject"]),
        ("UploadPart", {}, ["s3:PutObject"]),
        ("DeleteObject", {}, ["s3:DeleteObject"]),
        ("DeleteObject", {"versionId": "v"}, ["s3:DeleteObjectVersion"]),
        ("ListObjects", {}, ["s3:ListBucket"]),
        ("ListObjectsV2", {}, ["s3:ListBucket"]),
        ("CopyObject", {"x-amz-copy-source": "src/a%20b"}, ["s3:PutObject", "s3:GetObject"]),
    ],
)
def test_event_name_is_not_assumed_to_be_the_iam_action(s3_event, name, params, actions):
    s3_event["eventName"] = name
    s3_event["requestParameters"].update(params)
    fields = normalize(s3_event).fields
    assert [item["action"] for item in fields["iam_actions"]] == actions
    if name.startswith("List"):
        assert fields["resource_arn"] == "arn:aws:s3:::synthetic-example-bucket"
    if name == "CopyObject":
        assert fields["iam_actions"][1]["resource_arn"] == "arn:aws:s3:::src/a b"


def test_unsupported_api_is_unknown_not_guessed(s3_event):
    s3_event["eventName"] = "GetObjectTagging"
    fields = normalize(s3_event).fields
    assert fields["action_status"] is ActionStatus.UNSUPPORTED
    assert fields["iam_actions"] == []
    assert fields["outcome"] is EventOutcome.UNKNOWN
    assert fields["unknown_fields"]["resource_arn"] == "unsupported_api"
    assert fields["event_name"] == "GetObjectTagging"


def test_iam_change_does_not_invent_role_path(iam_event):
    fields = normalize(iam_event).fields
    assert fields["iam_actions"] == [{"action": "iam:PutRolePolicy", "resource_arn": None}]
    assert (fields["resource_type"], fields["resource_name"]) == ("iam_role", "reader")
    assert fields["unknown_fields"]["resource_arn"] == "path_not_in_event"
    assert fields["unknown_fields"]["bucket"] == "not_applicable"


@pytest.mark.parametrize(
    ("changes", "outcome"),
    [
        ({"errorCode": "AccessDenied"}, EventOutcome.DENIED),
        ({"errorCode": "NoSuchKey"}, EventOutcome.FAILED),
        ({"errorMessage": "x"}, EventOutcome.UNKNOWN),
        ({"responseElements": {"errorCode": "x"}}, EventOutcome.UNKNOWN),
        ({}, EventOutcome.SUCCEEDED),
    ],
)
def test_outcome(s3_event, changes, outcome):
    fields = normalize({**s3_event, **changes}).fields
    assert fields["outcome"] is outcome
    assert ("outcome" in fields["unknown_fields"]) == (outcome is EventOutcome.UNKNOWN)


def test_access_point_alias_is_not_reported_as_bucket(s3_event):
    s3_event["requestParameters"]["bucketName"] = "example-s3alias"
    assert normalize(s3_event).fields["bucket"] == "synthetic-example-bucket"  # từ resources
    del s3_event["resources"]
    fields = normalize(s3_event).fields
    assert fields["bucket"] is None
    assert fields["unknown_fields"]["bucket"] == "access_point_not_resolved"


@pytest.mark.parametrize("junk", [None, 5, "x", [], ["x"], {}, {"arn": 1}])
@pytest.mark.parametrize(
    "field", ["userIdentity", "requestParameters", "resources", "responseElements", "eventName"]
)
def test_malformed_fields_never_crash_and_always_explain_nulls(s3_event, field, junk):
    s3_event[field] = junk
    fields = normalize(s3_event).fields
    unknown = fields["unknown_fields"]
    unexplained = {k for k, v in fields.items() if v is None and k not in unknown}
    assert unexplained <= {"error_code"}


def test_empty_event_is_entirely_unknown():
    result = normalize({})
    assert result.issuer is None and result.session is None
    assert result.fields["action_status"] is ActionStatus.UNSUPPORTED
    assert {"identity_id", "session_ref", "workload_id", "outcome", "event_name"} <= set(
        result.fields["unknown_fields"]
    )


@pytest.mark.parametrize(
    ("path", "value", "reason"),
    [
        (("sessionContext", "sessionIssuer", "principalId"), None, "missing"),
        (("sessionContext", "sessionIssuer", "arn"), "not-an-arn", "invalid"),
        (("sessionContext", "sessionIssuer", "userName"), "other", "issuer_inconsistent"),
        (("sessionContext", "sessionIssuer", "accountId"), "444455556666", "issuer_inconsistent"),
        (("principalId",), "AROAOTHER:session", "issuer_inconsistent"),
        (
            ("arn",),
            "arn:aws:sts::111122223333:assumed-role/other/session",
            "issuer_inconsistent",
        ),
        (("type",), "IAMUser", "not_role_session"),
    ],
)
def test_role_is_linked_only_with_consistent_issuer(s3_event, path, value, reason):
    target = s3_event["userIdentity"]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    result = normalize(s3_event)
    assert result.issuer is None
    assert result.fields["unknown_fields"]["identity_id"] == reason


def test_session_reference_separates_credentials_and_needs_evidence(s3_event):
    first = normalize(s3_event).session
    assert normalize(copy.deepcopy(s3_event)).session == first
    assert "i-0000" not in first.session_ref

    rotated = copy.deepcopy(s3_event)
    rotated["userIdentity"]["accessKeyId"] = hash_access_key("another")
    assert normalize(rotated).session.session_ref != first.session_ref

    bare = copy.deepcopy(s3_event)
    del bare["userIdentity"]["accessKeyId"]
    del bare["userIdentity"]["sessionContext"]["attributes"]
    result = normalize(bare)
    assert result.issuer is not None and result.session is None


def test_instance_is_linked_only_from_credential_scope(s3_event):
    arn = "arn:aws:ec2:us-east-1:111122223333:instance/i-00000000000000001"
    s3_event["userIdentity"]["inScopeOf"] = {
        "issuerType": "AWS::EC2::Instance",
        "credentialsIssuedTo": arn,
    }
    result = normalize(s3_event)
    assert result.session.issued_to_instance_arn == arn
    assert "workload_id" not in result.fields["unknown_fields"]


def test_redaction_removes_secrets_and_is_stable():
    key = "ASIASYNTHETICEXAMPLE"
    event = {
        "userIdentity": {"accessKeyId": key},
        "responseElements": {
            "credentials": {"accessKeyId": key, "sessionToken": "SENSITIVE", "expiration": "x"}
        },
        "requestParameters": {
            "X-Amz-Signature": "SENSITIVE",
            "url": f"https://x/?X-Amz-Credential=SENSITIVE&X-Amz-Security-Token=SENSITIVE&a={key}",
            "nested": [{"secretAccessKey": "SENSITIVE"}],
            "key": "reports/a.txt",
        },
        "additionalEventData": {"SignatureVersion": "SigV4"},
        "password": None,
    }
    clean = redact(event)
    assert "SENSITIVE" not in str(clean) and key not in str(clean)
    assert clean["userIdentity"]["accessKeyId"] == hash_access_key(key)
    assert clean["responseElements"]["credentials"]["accessKeyId"] == hash_access_key(key)
    assert clean["requestParameters"]["key"] == "reports/a.txt"
    assert clean["additionalEventData"]["SignatureVersion"] == "SigV4"
    assert clean["password"] is None
    assert redact(clean) == clean
