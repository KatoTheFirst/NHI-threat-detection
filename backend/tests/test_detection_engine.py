"""Các tình huống của Phase 5, chạy từ log CloudTrail Synthetic tới cảnh báo và API."""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from app.analysis import profiles
from app.analysis.profiles import ProfileInput
from app.db.models import (
    Alert,
    AlertHistory,
    AlertPriority,
    AlertStatus,
    Classification,
    CollectionJob,
    IamPolicySnapshot,
    Incident,
    PolicyType,
)
from app.detection.engine import DetectionEngine
from app.main import create_app
from tests.test_api import restore_logging  # noqa: F401
from tests.test_baselines import END
from tests.test_baselines import Lab as BaselineLab
from tests.test_signals import START
from tests.test_signals import Lab as SignalLab

C = Classification
BUCKET = "synthetic-example-bucket"
READ = {"action": "s3:GetObject", "bucket": BUCKET, "prefix": "reports/"}
WRITE = {"action": "s3:PutObject", "bucket": BUCKET, "prefix": "summary/"}
NETWORK = {"approved_cidrs": ["192.0.2.0/24"]}
AT = END + timedelta(days=1, hours=1, minutes=5)
KEY = "reports/2026-01-27/1.csv"
OTHER_IP = "198.51.100.7"
TOKEN = "synthetic-admin-token-0123456789abcdef"


class Lab(BaselineLab):
    policy = SignalLab.policy
    profile = SignalLab.profile

    def ready(self, baseline=False, **profile):
        """Role đã có trong log, có policy, hồ sơ và tùy chọn baseline."""
        if baseline:
            self.job()
        else:
            self.load(self.record_at(AT - timedelta(days=20), key=KEY))
        self.policy(allow("s3:GetObject", "reports/*"), allow("s3:PutObject", "summary/*"))
        self.profile(READ, WRITE, **{**NETWORK, **profile})
        if baseline:
            [draft] = self.build()
            self.approve(draft)
        return self

    def detect(self, everything=False):
        self.summary = DetectionEngine(self.session, self.dataset).run()
        alerts = self.session.scalars(
            select(Alert)
            .where(Alert.dataset_id == self.dataset.id, Alert.is_current)
            .execution_options(populate_existing=True)
        ).all()
        kept = [a for a in alerts if everything or a.classification is not C.INSUFFICIENT_EVIDENCE]
        # Trùng phân loại thì giữ cảnh báo ưu tiên cao nhất.
        kept.sort(key=lambda alert: list(AlertPriority).index(alert.priority), reverse=True)
        return {alert.classification: alert for alert in kept}

    def count(self, model):
        return self.session.scalar(
            select(func.count()).select_from(model).where(model.dataset_id == self.dataset.id)
        )


def allow(action, path):
    return {"Effect": "Allow", "Action": action, "Resource": f"arn:aws:s3:::{BUCKET}/{path}"}


@pytest.fixture
def lab(committed_dataset, trail_records, tmp_path):
    return Lab(*committed_dataset, trail_records[0], tmp_path)


def codes(items):
    return {item["code"] for item in items}


def test_normal_activity_has_no_alert(lab):
    lab.ready(baseline=True)
    lab.load(*(lab.record_at(AT + timedelta(seconds=i), key=KEY) for i in range(20)))
    assert lab.detect() == {}


def test_unused_excess_permission_is_only_configuration(lab):
    lab.ready()
    lab.policy(allow("s3:*", "*"), observed_at=END)
    found = lab.detect()
    assert set(found) == {C.CONFIGURATION_EXPOSURE}
    alert = found[C.CONFIGURATION_EXPOSURE]
    assert (alert.priority, alert.event_count, alert.incident_id) == ("low", 0, None)
    assert alert.evidence["priority_reason"]["code"] == "excess_not_observed_in_use"
    assert alert.evidence["configuration"]["excess_count"] > 0
    assert "log_may_be_incomplete" in codes(alert.limitations)


def test_successful_access_outside_scope(lab):
    lab.ready()
    ids = lab.load(
        *(lab.record_at(AT + timedelta(seconds=i), key=f"payroll/{i}") for i in range(3))
    )
    found = lab.detect()
    assert set(found) == {C.BUSINESS_SCOPE_VIOLATION}
    alert = found[C.BUSINESS_SCOPE_VIOLATION]
    assert (alert.priority, alert.confidence, alert.event_count) == ("medium", "high", 3)
    evidence = alert.evidence
    assert evidence["identity"]["arn"].endswith(":role/lab/reader")
    assert set(evidence["actual"]["event_ids"]) == set(map(str, ids))
    assert evidence["actual"]["outcomes"] == {"succeeded": 3}
    assert evidence["actual"]["data_sources"] == ["cloudtrail_file"]
    assert evidence["expected"]["business_profiles"][0]["scopes"][0]["prefix"] == "reports/"
    assert evidence["dataset"]["data_status"] == "synthetic"
    assert evidence["policy_versions"][0]["policy"] == "synthetic"
    assert "policy_contradicts_outcome" in codes(alert.limitations)
    assert alert.recommendations


def test_denied_access_outside_scope_is_an_attempt(lab):
    lab.ready()
    lab.load(lab.record_at(AT, "DeleteObject", KEY, errorCode="AccessDenied", source_ip=OTHER_IP))
    found = lab.detect()
    assert set(found) == {C.ATTEMPTED_SCOPE_VIOLATION}
    alert = found[C.ATTEMPTED_SCOPE_VIOLATION]
    assert alert.priority == "low"
    assert alert.evidence["actual"]["outcomes"] == {"denied": 1}
    assert "denied_is_not_abuse" in codes(alert.limitations)


def test_new_behavior_inside_scope_is_an_anomaly_not_a_violation(lab):
    lab.ready(baseline=True)
    lab.load(lab.record_at(AT, key="reports/archive/1.csv"))
    found = lab.detect()
    assert set(found) == {C.BEHAVIORAL_ANOMALY}
    alert = found[C.BEHAVIORAL_ANOMALY]
    assert (alert.priority, alert.evidence["aspects"]) == ("low", ["operation"])
    assert alert.evidence["expected"]["baselines"][0]["version"] == 1


def test_many_signs_together_are_suspected_abuse(lab):
    lab.ready(baseline=True)
    lab.load(
        lab.record_at(AT, "DeleteObject", KEY, source_ip=OTHER_IP, user_agent="curl/8"),
        lab.record_at(AT + timedelta(minutes=1), key=KEY, source_ip=OTHER_IP, user_agent="curl/8"),
    )
    found = lab.detect()
    alert = found[C.SUSPECTED_NHI_ABUSE]
    assert alert.priority == "critical"
    assert alert.confidence != "high"
    assert alert.event_count == 1
    assert {"operation", "origin", "client"} <= set(alert.evidence["correlation"]["aspects"])
    assert "suspicion_is_not_proof" in codes(alert.limitations)
    [incident] = lab.session.scalars(select(Incident).where(Incident.dataset_id == lab.dataset.id))
    assert incident.classification is C.SUSPECTED_NHI_ABUSE
    assert incident.alert_count == 2


def test_missing_or_contradictory_identity_is_insufficient_evidence(lab):
    lab.ready()
    broken = lab.record_at(AT, "DeleteObject", KEY)
    broken["userIdentity"]["sessionContext"]["sessionIssuer"]["userName"] = "someone-else"
    lab.load(broken)
    assert lab.detect() == {}
    alerts = lab.session.scalars(
        select(Alert).where(Alert.dataset_id == lab.dataset.id, Alert.identity_id.is_(None))
    ).all()
    assert [alert.classification for alert in alerts] == [C.INSUFFICIENT_EVIDENCE]
    assert "identity_unknown" in alerts[0].evidence["missing"]


def test_no_profile_never_becomes_a_violation(lab):
    lab.load(lab.record_at(AT, "DeleteObject", KEY))
    found = lab.detect(everything=True)
    assert set(found) == {C.INSUFFICIENT_EVIDENCE}
    assert "no_approved_profile" in found[C.INSUFFICIENT_EVIDENCE].evidence["missing"]


def test_policy_change_shortly_before_a_violation_is_correlated(lab, trail_records):
    lab.ready()
    change = {
        **trail_records[1],
        "eventID": str(uuid.uuid4()),
        "eventTime": (AT - timedelta(hours=2)).isoformat(),
    }
    lab.load(change, lab.record_at(AT, key="payroll/1"))
    alert = lab.detect()[C.SUSPECTED_NHI_ABUSE]
    [found] = alert.evidence["correlation"]["permission_changes"]
    assert (found["event_id"], found["api"]) == (change["eventID"], "iam:PutRolePolicy")
    assert alert.confidence == "low"


def test_managed_policy_change_is_linked_through_attachment(lab, trail_records):
    lab.ready()
    arn = "arn:aws:iam::111122223333:policy/shared"
    job = lab.repository.add(CollectionJob(source="synthetic"))
    lab.repository.add(
        IamPolicySnapshot(
            identity_id=lab.identity.id,
            collection_job_id=job.id,
            policy_type=PolicyType.MANAGED,
            policy_name="shared",
            policy_arn=arn,
            observed_at=AT - timedelta(days=30),
        )
    )
    lab.session.commit()
    change = {
        **trail_records[1],
        "eventID": str(uuid.uuid4()),
        "eventName": "CreatePolicyVersion",
        "requestParameters": {"policyArn": arn},
        "eventTime": (AT - timedelta(hours=1)).isoformat(),
    }
    lab.load(change, lab.record_at(AT, key="payroll/1"))
    alert = lab.detect()[C.SUSPECTED_NHI_ABUSE]
    assert (
        alert.evidence["correlation"]["permission_changes"][0]["api"] == "iam:CreatePolicyVersion"
    )


def test_rerun_changes_nothing(lab):
    lab.ready()
    lab.load(lab.record_at(AT, key="payroll/1"))
    lab.detect()
    before = (lab.count(Alert), lab.count(AlertHistory), lab.count(Incident))
    lab.detect()
    assert (lab.count(Alert), lab.count(AlertHistory), lab.count(Incident)) == before
    assert "alerts_updated" not in lab.summary


def test_late_event_escalates_and_reopens_the_same_alert(lab):
    lab.ready()
    lab.load(lab.record_at(AT, key="payroll/1"))
    first = lab.detect()[C.BUSINESS_SCOPE_VIOLATION]
    first.status, first.resolution = AlertStatus.CLOSED, "legitimate"
    lab.session.commit()

    lab.load(lab.record_at(AT - timedelta(minutes=30), key=KEY, source_ip=OTHER_IP))
    raised = lab.detect()[C.SUSPECTED_NHI_ABUSE]
    assert raised.id == first.id
    assert (raised.status, raised.resolution) == (AlertStatus.OPEN, None)
    history = lab.session.scalars(
        select(AlertHistory)
        .where(AlertHistory.alert_id == raised.id)
        .order_by(AlertHistory.revision)
    ).all()
    assert [row.reason for row in history] == ["created", "reopened_by_new_evidence"]
    assert history[0].snapshot["classification"] == "business_scope_violation"


def test_alert_without_support_is_kept_but_marked(lab):
    lab.ready()
    lab.load(lab.record_at(AT, key="payroll/1"))
    alert = lab.detect()[C.BUSINESS_SCOPE_VIOLATION]
    # Hồ sơ mới thừa nhận tài nguyên này.
    scopes = [READ, WRITE, {**READ, "prefix": "payroll/"}]
    data = ProfileInput(purpose="x", scopes=scopes, valid_from=START, **NETWORK)
    draft = profiles.create_draft(lab.repository, lab.identity, data)
    profiles.approve(lab.session, draft, 1, "synthetic-reviewer", replace_current=True)
    lab.session.commit()

    assert lab.detect() == {}
    kept = lab.session.get(Alert, alert.id, populate_existing=True)
    assert (kept.is_current, kept.status) == (False, AlertStatus.OPEN)


def test_api(lab, settings):
    lab.ready()
    lab.load(
        lab.record_at(AT, key="payroll/1"),
        lab.record_at(AT + timedelta(minutes=2), key=KEY),
        lab.record_at(AT + timedelta(minutes=3), "DeleteObject", KEY, errorCode="AccessDenied"),
    )
    lab.detect()
    app = create_app(settings.model_copy(update={"api_admin_token": SecretStr(TOKEN)}))
    dataset = lab.dataset.name
    with TestClient(app) as client:
        for path in ("signals", "alerts", "incidents"):
            assert client.get(f"/api/v1/{path}?dataset={dataset}").status_code == 401
        client.headers["Authorization"] = f"Bearer {TOKEN}"

        def get(path, **params):
            response = client.get(f"/api/v1/{path}", params=params)
            assert response.status_code == 200, response.text
            return response.json()

        signals = get("signals", dataset=dataset, type="ResourceOutsideBusinessScope")["items"]
        assert signals[0]["evidence"]["event_id"]
        assert client.get(f"/api/v1/signals?dataset={dataset}&type=x").status_code == 422

        seen, cursor = [], None
        while True:
            page = get("alerts", dataset=dataset, limit=1, **({"cursor": cursor} if cursor else {}))
            seen += [item["classification"] for item in page["items"]]
            if not (cursor := page["next_cursor"]):
                break
        assert sorted(seen) == [
            "attempted_scope_violation",
            "business_scope_violation",
            "insufficient_evidence",
        ]
        [alert] = get("alerts", dataset=dataset, classification="business_scope_violation")["items"]
        path = f"alerts/{alert['id']}"
        detail = get(path)
        assert detail["evidence"]["actual"] and detail["evidence"]["expected"]
        assert detail["signals"] and detail["limitations"] and detail["recommendations"]

        events = get(f"{path}/events")
        assert [item["relation"] for item in events["items"]] == [
            "trigger",
            "same_session",
            "same_session",
        ]
        assert events["items"][0]["source_ref"].startswith("file:")
        assert get(f"{path}/events", limit=2)["next_offset"] == 2

        [incident] = get("incidents", dataset=dataset)["items"]
        assert len(get(f"incidents/{incident['id']}")["alerts"]) == 2

        identity = get(f"identities/{alert['identity_id']}")
        assert identity["open_alerts"]["business_scope_violation"] == 1
        assert "no_approved_baseline" in identity["unknown_reasons"]
        assert identity["events"] == 4

        def patch(**body):
            return client.patch(f"/api/v1/{path}", json={"reason": "Đã hỏi chủ nghiệp vụ", **body})

        assert patch(status="closed", revision=1).status_code == 422  # thiếu kết luận
        assert patch(status="reviewing", revision=1, resolution="legitimate").status_code == 422
        assert patch(status="reviewing", revision=1, reason=" ").status_code == 422
        assert patch(status="reviewing", revision=1).json()["status"] == "reviewing"
        assert patch(status="open", revision=1).status_code == 409  # bản đã cũ
        closed = patch(status="closed", revision=2, resolution="legitimate").json()
        assert (closed["status"], closed["resolution"]) == ("closed", "legitimate")
        assert patch(status="reviewing", revision=3).status_code == 409
        history = get(f"{path}/history")
        assert [(row["kind"], row["actor_ref"]) for row in history] == [
            ("created", "system"),
            ("status", "local-admin"),
            ("status", "local-admin"),
        ]
        missing = uuid.uuid4()
        for name in ("alerts", "incidents", "identities"):
            assert client.get(f"/api/v1/{name}/{missing}").status_code == 404
