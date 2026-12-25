"""Chạy từ log CloudTrail và policy Synthetic tới tín hiệu trong database."""

import copy
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.analysis import profiles, signals
from app.analysis.permissions import permission_report
from app.analysis.profiles import ProfileInput
from app.analysis.signal_store import list_signals
from app.cloudtrail.collector import import_files
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.db.models import (
    CollectionJob,
    DetectionSignal,
    IamPolicySnapshot,
    PolicyType,
    ProfileOrigin,
    ProfileStatus,
    SignalCategory,
    WorkloadSnapshot,
)
from app.repository import DatasetRepository
from app.schemas import sha256_json
from tests.aws_fakes import log_file

BUCKET = "synthetic-example-bucket"
INSTANCE = "arn:aws:ec2:us-east-1:111122223333:instance/i-00000000000000001"
READ = {"action": "s3:GetObject", "bucket": BUCKET, "prefix": "reports/"}
START = datetime(2026, 1, 1, tzinfo=UTC)


class Lab:
    def __init__(self, session, dataset, record, tmp_path):
        self.session, self.dataset, self.record = session, dataset, record
        self.path = tmp_path / "log"
        self.repository = DatasetRepository(session, dataset.id)
        self.number = 500
        self.identity = self.repository.get_or_create_identity(
            "111122223333",
            "arn:aws:iam::111122223333:role/lab/reader",
            "AROASYNTHETICEXAMPLE1",
            "reader",
        )
        session.commit()

    def event(self, name="GetObject", key="reports/a.txt", **changes):
        record = copy.deepcopy(self.record)
        self.number += 1
        record["eventID"] = f"00000000-0000-4000-8000-{self.number:012d}"
        record["eventName"] = name
        record["requestParameters"]["key"] = key
        scope = changes.pop("issued_to", None)
        if scope:
            record["userIdentity"]["inScopeOf"] = {
                "issuerType": "AWS::EC2::Instance",
                "credentialsIssuedTo": scope,
            }
        record.update(changes)
        self.path.write_bytes(log_file(record))
        import_files(self.session, self.dataset, [self.path])

    def policy(self, *statements, readable=True, observed_at=START):
        job = self.repository.add(CollectionJob(source="synthetic"))
        document = {"Version": "2012-10-17", "Statement": list(statements)} if readable else None
        self.repository.add(
            IamPolicySnapshot(
                identity_id=self.identity.id,
                collection_job_id=job.id,
                policy_type=PolicyType.INLINE,
                policy_name="synthetic",
                document=document,
                document_sha256=document and sha256_json(document),
                observed_at=observed_at,
            )
        )
        self.session.commit()

    def profile(self, *scopes, approved=True, retroactive=False, **changes):
        data = ProfileInput(purpose="x", scopes=list(scopes), valid_from=START, **changes)
        profile = profiles.create_draft(self.repository, self.identity, data)
        if approved:
            profiles.approve(self.session, profile, 1, "synthetic-reviewer")
            if not retroactive:
                profile.approved_at = START  # giả lập hồ sơ được duyệt trước sự kiện
        self.session.commit()
        return profile

    def analyze(self):
        runner = signals.SignalRunner(self.session, self.dataset, NORMALIZER_VERSION)
        self.summary = runner.run()
        return {s.rule_id: s for s in list_signals(self.session, self.dataset)}


@pytest.fixture
def lab(committed_dataset, trail_records, tmp_path):
    return Lab(*committed_dataset, trail_records[0], tmp_path)


def codes(items):
    return {item["code"] for item in items}


ALLOW_READ = {
    "Effect": "Allow",
    "Action": "s3:GetObject",
    "Resource": f"arn:aws:s3:::{BUCKET}/reports/*",
}


def test_activity_inside_scope_has_no_signal(lab):
    lab.policy(ALLOW_READ)
    lab.profile(READ, expected_workloads=[INSTANCE], approved_cidrs=["192.0.2.0/24"])
    lab.event(issued_to=INSTANCE)
    assert lab.analyze() == {}
    assert lab.summary == {"identities_evaluated": 1, "events_evaluated": 1}


@pytest.mark.parametrize(
    ("event", "rule", "reasons"),
    [
        (
            {"name": "DeleteObject"},
            "ActionOutsideBusinessScope",
            {"action_not_in_profile", "request_succeeded"},
        ),
        (
            {"name": "DeleteObject", "errorCode": "AccessDenied"},
            "ActionOutsideBusinessScope",
            {"action_not_in_profile", "request_denied"},
        ),
        (
            {"key": "private/a.txt"},
            "ResourceOutsideBusinessScope",
            {"resource_not_in_profile", "request_succeeded"},
        ),
        (
            {"key": "reports-old/a.txt"},  # ranh giới dấu /
            "ResourceOutsideBusinessScope",
            {"resource_not_in_profile", "request_succeeded"},
        ),
    ],
)
def test_activity_outside_scope(lab, event, rule, reasons):
    lab.policy(ALLOW_READ)
    lab.profile(READ)
    lab.event(**event)
    signal = lab.analyze()[rule]
    assert signal.category is SignalCategory.ACTIVITY
    assert codes(signal.reasons) == reasons
    assert signal.confidence == "high"
    assert "not_proof_of_abuse" in codes(signal.limitations)
    assert signal.evidence["event_id"].endswith("501")
    assert signal.evidence["identity_arn"] == lab.identity.arn
    assert signal.evidence["profile"]["version"] == 1
    assert signal.evidence["declared_permission"]["policies"][0]["policy"] == "synthetic"
    assert signal.evidence["declared_permission"]["decisions"][0]["decision"] == "not_declared"


def test_excess_permission_is_configuration_not_activity(lab):
    lab.policy({"Effect": "Allow", "Action": "s3:*", "Resource": "*"})
    lab.profile(READ)
    found = lab.analyze()
    assert set(found) == {"ExcessiveDeclaredPermission"}
    signal = found["ExcessiveDeclaredPermission"]
    assert signal.category is SignalCategory.CONFIGURATION
    assert signal.normalized_event_id is None
    assert signal.confidence == "high"
    assert {"effective_permission_unknown", "not_activity"} == codes(signal.limitations)
    assert signal.evidence["excess"][0]["resource"] == "*"


def test_explicit_deny_removes_excess(lab):
    lab.policy(
        {"Effect": "Allow", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{BUCKET}/*"},
        {
            "Effect": "Deny",
            "Action": "s3:*",
            "NotResource": f"arn:aws:s3:::{BUCKET}/reports/*",
        },
    )
    lab.profile(READ)
    assert lab.analyze() == {}


def test_unreadable_policy_gives_insufficient_context(lab):
    lab.policy(readable=False)
    lab.profile(READ)
    signal = lab.analyze()["InsufficientContext"]
    assert signal.result == "insufficient_evidence"
    assert codes(signal.reasons) == {"document_not_readable"}
    assert signal.confidence is None


@pytest.mark.parametrize(
    ("draft", "reason"), [(True, "only_unapproved_profile"), (False, "no_approved_profile")]
)
def test_unapproved_profile_is_never_used(lab, draft, reason):
    if draft:
        lab.profile(READ, approved=False)
    lab.event("DeleteObject")
    found = lab.analyze()
    assert set(found) == {"InsufficientContext", "UnmappedWorkload"}
    assert codes(found["InsufficientContext"].reasons) == {reason}


def test_missing_context_is_reported_not_assumed(lab):
    lab.profile(READ)
    lab.event()
    found = lab.analyze()
    assert found["UnmappedWorkload"].result == "unknown"
    assert codes(found["UnmappedWorkload"].reasons) == {"session_name_only"}
    assert codes(found["InsufficientContext"].reasons) == {"no_approved_network"}


def test_unsupported_api_and_unknown_identity(lab):
    lab.event("GetObjectTagging")
    lab.event(userIdentity={"type": "AssumedRole"})
    rows = signals_for(lab)
    reasons = [codes(row.reasons) for row in rows if row.rule_id == "InsufficientContext"]
    assert any("unsupported_api" in item for item in reasons)
    assert any("identity_unknown" in item for item in reasons)


def signals_for(lab):
    lab.analyze()
    return list_signals(lab.session, lab.dataset)


def test_iam_users_and_other_services_are_not_evaluated(lab, trail_records):
    lab.event(userIdentity={"type": "IAMUser", "arn": "arn:aws:iam::111122223333:user/x"})
    lab.event(eventSource="iam.amazonaws.com")
    assert lab.analyze() == {}


def test_network_and_workload_mismatch(lab):
    other = INSTANCE[:-1] + "2"
    lab.profile(READ, expected_workloads=[other], approved_cidrs=["198.51.100.0/24"])
    lab.event(issued_to=INSTANCE, vpcEndpointId=None)
    found = lab.analyze()
    assert found["UnexpectedNetworkContext"].confidence == "low"
    assert codes(found["UnexpectedNetworkContext"].limitations) == {"network_not_proof_of_origin"}
    assert codes(found["UnmappedWorkload"].reasons) == {"workload_not_in_profile"}
    assert codes(found["UnmappedWorkload"].limitations) == {"credentials_may_move"}


def test_hours_and_workload_must_match_on_the_same_scope(lab):
    lab.profile(
        {**READ, "utc_hour_start": 20, "utc_hour_end": 4},
        {**READ, "prefix": "reports/a", "workload_arn": INSTANCE},
        expected_workloads=[INSTANCE],
        approved_cidrs=["192.0.2.0/24"],
    )
    lab.event()  # 08:00 UTC, chưa rõ workload
    found = lab.analyze()
    assert codes(found["InsufficientContext"].reasons) == {"scope_workload_unresolved"}
    lab.event(key="reports/b.txt")
    assert codes(lab.analyze()["ActionOutsideBusinessScope"].reasons) == {
        "outside_approved_hours",
        "request_succeeded",
    }


def test_scope_reserved_for_another_workload(lab):
    other = INSTANCE[:-1] + "2"
    lab.profile({**READ, "workload_arn": other}, expected_workloads=[other, INSTANCE])
    lab.event(issued_to=INSTANCE)
    signal = lab.analyze()["ResourceOutsideBusinessScope"]
    assert "scope_for_other_workload" in codes(signal.reasons)


def test_retroactive_approval_lowers_confidence(lab):
    lab.profile(READ, retroactive=True)
    lab.event("DeleteObject")
    signal = lab.analyze()["ActionOutsideBusinessScope"]
    assert signal.confidence == "medium"
    assert "profile_approved_after_event" in codes(signal.limitations)


def test_policy_seen_only_after_the_event_is_a_limitation(lab):
    lab.policy(ALLOW_READ, observed_at=datetime(2026, 2, 1, tzinfo=UTC))
    lab.profile(READ)
    lab.event("DeleteObject")
    signal = lab.analyze()["ActionOutsideBusinessScope"]
    assert "policy_snapshot_after_event" in codes(signal.limitations)


def test_reanalysis_is_idempotent_and_keeps_history(lab):
    lab.profile(READ)
    lab.event("DeleteObject")
    lab.analyze()
    lab.analyze()
    assert "records_written" not in lab.summary

    # Phiên bản mới, có hiệu lực từ cùng thời điểm, cho phép xóa.
    data = ProfileInput(
        purpose="x", scopes=[READ, {**READ, "action": "s3:DeleteObject"}], valid_from=START
    )
    second = profiles.create_draft(lab.repository, lab.identity, data)
    profiles.approve(lab.session, second, 1, "synthetic-reviewer", replace_current=True)
    lab.session.commit()
    assert "ActionOutsideBusinessScope" not in lab.analyze()

    history = lab.session.scalars(
        select(DetectionSignal)
        .where(
            DetectionSignal.dataset_id == lab.dataset.id,
            DetectionSignal.rule_id == "ActionOutsideBusinessScope",
        )
        .order_by(DetectionSignal.input_revision)
    )
    assert [(s.input_revision, s.result.value) for s in history] == [(1, "match"), (2, "no_match")]


def test_suggestion_stays_a_draft_and_is_labelled(lab):
    lab.policy(
        {"Effect": "Allow", "Action": "s3:PutObject", "Resource": f"arn:aws:s3:::{BUCKET}/out/*"},
        {"Effect": "Allow", "Action": "s3:DeleteObject", "Resource": "*"},
    )
    workload = lab.repository.get_or_create_workload("111122223333", INSTANCE)
    job = lab.repository.add(CollectionJob(source="synthetic"))
    lab.repository.add(
        WorkloadSnapshot(
            collection_job_id=job.id,
            workload_id=workload.id,
            observed_at=START,
            region="us-east-1",
            ip_addresses={},
            tags={},
            identity_id=lab.identity.id,
            role_link="observed",
        )
    )
    lab.session.commit()
    lab.event()
    lab.event("DeleteObject", errorCode="AccessDenied")  # bị từ chối thì không phải nghiệp vụ

    profile = profiles.suggest(lab.repository, lab.identity, NORMALIZER_VERSION)
    lab.session.commit()

    assert (profile.status, profile.origin) == (ProfileStatus.DRAFT, ProfileOrigin.SUGGESTED)
    assert profile.purpose == ""
    assert {(s.action, s.prefix) for s in profile.scopes} == {
        ("s3:GetObject", "reports/"),
        ("s3:PutObject", "out/"),
    }
    assert [s["source"] for s in profile.suggestion_basis["scopes"]] == [
        "observed_events",
        "declared_policy",
    ]
    assert profile.suggestion_basis["broad_or_uncertain_grants_skipped"] == 1
    assert profile.expected_workloads == [INSTANCE]
    assert codes(lab.analyze()["InsufficientContext"].reasons) >= {"only_unapproved_profile"}


def test_permission_report_keeps_the_three_kinds_apart(lab):
    lab.policy(ALLOW_READ)
    profile = lab.profile(READ)
    lab.event()
    lab.event("DeleteObject", errorCode="AccessDenied")
    now = datetime.now(UTC) + timedelta(seconds=1)
    report = permission_report(lab.repository, lab.identity.id, profile, now, NORMALIZER_VERSION)
    assert report["declared"]["completeness"] == "partial"
    assert "scp" in report["declared"]["not_evaluated"]
    assert [g["action"] for g in report["declared"]["grants"]] == ["s3:GetObject"]
    assert report["expected"]["scopes"] == [READ]
    assert {(o["event_name"], o["outcome"].value) for o in report["observed"]} == {
        ("GetObject", "succeeded"),
        ("DeleteObject", "denied"),
    }

    empty = lab.repository.get_or_create_identity(
        "111122223333", "arn:aws:iam::111122223333:role/empty", None, "empty"
    )
    report = permission_report(lab.repository, empty.id, None, now, NORMALIZER_VERSION)
    assert report["declared"]["completeness"] == "unknown"
    assert report["expected"] is None


def test_every_reason_has_an_explanation():
    import re
    from pathlib import Path

    folder = Path(signals.__file__).parent
    text = (folder / "context.py").read_text(encoding="utf-8")
    returned = set(re.findall(r"Match\.\w+, \"(\w+)\"", text)) - {
        "workload_in_profile", "vpc_endpoint_in_profile", "source_ip_in_profile"
    }  # fmt: skip
    assert returned <= set(signals.DETAILS)
