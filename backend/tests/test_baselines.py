"""Chạy fixture hành vi có nhãn từ log CloudTrail tới tín hiệu."""

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.analysis import baselines
from app.analysis.baselines import LearningInput
from app.analysis.service import analyze_dataset
from app.analysis.signal_store import list_signals
from app.cloudtrail.collector import import_files
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import ConflictError, InvalidInputError
from app.db.models import BehavioralProfile, Coverage, DetectionSignal, Identity, ProfileStatus
from app.main import create_app
from app.repository import DatasetRepository
from tests.aws_fakes import log_file
from tests.test_api import restore_logging  # noqa: F401

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "synthetic_behavior.json").read_text(encoding="utf-8")
)
LEARNING = FIXTURE["learning"]
CASES = FIXTURE["cases"]
START = datetime.fromisoformat(LEARNING["start"])
END = START + timedelta(days=LEARNING["days"])
INSTANCE = "arn:aws:ec2:us-east-1:111122223333:instance/i-00000000000000001"
BEHAVIOR = {"NewAPI", "NewResource", "NewSource", "NewClient", "UnusualRequestFrequency"}


class Lab:
    def __init__(self, session, dataset, record, tmp_path):
        self.session, self.dataset, self.record = session, dataset, record
        self.path = tmp_path / "log"
        self.repository = DatasetRepository(session, dataset.id)

    def record_at(self, at, api="GetObject", key="reports/x/1.csv", instance=None, **changes):
        record = copy.deepcopy(self.record)
        record.pop("vpcEndpointId", None)
        record["eventID"] = str(uuid.uuid4())
        record["eventTime"] = at.isoformat()
        record["eventName"] = api
        record["requestParameters"]["key"] = key
        record["sourceIPAddress"] = changes.pop("source_ip", LEARNING["source_ip"])
        record["userAgent"] = changes.pop("user_agent", LEARNING["user_agent"])
        if instance:
            record["userIdentity"]["inScopeOf"] = {
                "issuerType": "AWS::EC2::Instance",
                "credentialsIssuedTo": instance,
            }
        return {**record, **changes}

    def load(self, *records):
        self.path.write_bytes(log_file(*records))
        assert import_files(self.session, self.dataset, [self.path]).rejected_count == 0
        return [uuid.UUID(record["eventID"]) for record in records]

    def job(self, start=START, days=LEARNING["days"], **changes):
        records = []
        reads = LEARNING["reads_per_day"]
        for day in range(days):
            at = start + timedelta(days=day, hours=LEARNING["hour"])
            folder = f"{at:%Y-%m-%d}"
            records += [
                self.record_at(
                    at + timedelta(seconds=i), key=f"reports/{folder}/{i}.csv", **changes
                )
                for i in range(reads[day % len(reads)])
            ]
            key = f"summary/{folder}/all.csv"
            records.append(self.record_at(at + timedelta(minutes=5), "PutObject", key, **changes))
        return self.load(*records)

    def case(self, case):
        at = datetime.fromisoformat(case["at"])
        options = {k: case[k] for k in ("source_ip", "user_agent", "api") if k in case}
        return self.load(
            *(
                self.record_at(at + timedelta(seconds=i), key=case["key"].format(i=i), **options)
                for i in range(case["count"])
            )
        )

    @property
    def identity(self):
        return self.session.scalars(
            select(Identity).where(Identity.dataset_id == self.dataset.id)
        ).one()

    def build(self, **changes):
        values = {"window_start": START, "window_end": END, "coverage_confirmed": True, **changes}
        self.analyze()
        created = baselines.build(
            self.repository, self.identity, LearningInput(**values), NORMALIZER_VERSION
        )
        self.session.commit()
        return created

    def approve(self, baseline, **options):
        baseline = self.session.get(BehavioralProfile, baseline.id)  # import tách object cũ
        baselines.approve(
            self.repository, baseline, "synthetic-reviewer", NORMALIZER_VERSION, **options
        )
        self.session.commit()
        return baseline

    def learned(self, **changes):
        self.job()
        [baseline] = self.build(**changes)
        return self.approve(baseline)

    def analyze(self):
        self.summary = analyze_dataset(self.session, self.dataset, NORMALIZER_VERSION)
        found = {}
        for signal in list_signals(self.session, self.dataset, limit=10_000):
            found.setdefault(signal.rule_id, []).append(signal)
        return found

    def behavior(self):
        return {rule: rows for rule, rows in self.analyze().items() if rule in BEHAVIOR}


@pytest.fixture
def lab(committed_dataset, trail_records, tmp_path):
    return Lab(*committed_dataset, trail_records[0], tmp_path)


def codes(items):
    return {item["code"] for item in items}


@pytest.mark.parametrize("case", CASES, ids=[f"{c['label']}: {c['name']}" for c in CASES])
def test_labelled_case(lab, case):
    assert (case["label"] == "normal") == (case["expected"] == [])
    baseline = lab.learned()
    lab.case(case)
    found = lab.behavior()
    assert sorted(found) == case["expected"]
    for rows in found.values():
        for signal in rows:
            assert signal.category == "behavior"
            assert signal.behavioral_profile_id == baseline.id
            assert signal.evidence["baseline"]["version"] == 1
            assert signal.evidence["observed"] and signal.evidence["history"]
            assert signal.reasons and "new_is_not_attack" in codes(signal.limitations)
            assert signal.confidence in ("low", "medium")


def test_evidence_explains_a_burst(lab):
    lab.learned()
    lab.case(next(c for c in CASES if c["count"] == 60))
    [signal] = lab.behavior()["UnusualRequestFrequency"]
    evidence = signal.evidence
    assert evidence["observed"]["requests"] == 60
    assert evidence["history"]["slot"] == "weekday:1"
    assert evidence["history"]["median"] == 20
    assert evidence["score"] > evidence["threshold"]
    assert evidence["window_start"] == "2026-01-27T01:00:00+00:00"
    assert signal.normalized_event_id is None


def test_cold_start_reports_insufficient_baseline_once(lab):
    lab.job(days=3)
    found = lab.analyze()
    assert not BEHAVIOR & set(found)
    [signal] = found["InsufficientBaseline"]
    assert codes(signal.reasons) == {"no_approved_baseline"}
    assert signal.confidence is None

    lab.build(window_end=START + timedelta(days=3))
    [signal] = lab.analyze()["InsufficientBaseline"]
    assert codes(signal.reasons) == {"only_unapproved_baseline"}


def test_too_little_data_cannot_be_approved(lab):
    lab.job(days=1)
    [baseline] = lab.build(window_end=START + timedelta(days=1))
    with pytest.raises(ConflictError, match="too little data"):
        lab.approve(baseline)


def test_partly_insufficient_baseline_compares_only_what_it_can(lab):
    lab.job(user_agent=None)
    [baseline] = lab.build()
    lab.approve(baseline)
    lab.load(lab.record_at(END + timedelta(days=1, hours=1), "DeleteObject", user_agent="new/1"))
    found = lab.analyze()
    assert BEHAVIOR & set(found) == {"NewAPI", "NewResource"}
    [signal] = found["InsufficientBaseline"]
    assert signal.evidence["missing"] == {"clients": "too_few_events"}


def test_unconfirmed_coverage_is_weaker_and_never_assumes_idle_hours(lab):
    baseline = lab.learned(coverage_confirmed=False)
    assert baseline.coverage is Coverage.UNKNOWN
    lab.case(next(c for c in CASES if c["at"].endswith("T14:05:00Z") and c["count"] == 20))
    lab.load(lab.record_at(END + timedelta(days=1, hours=1), "DeleteObject", "reports/x-1/a"))
    found = lab.analyze()
    assert "UnusualRequestFrequency" not in found
    assert found["InsufficientBaseline"][0].evidence["missing"]["frequency"]
    assert found["NewAPI"][0].confidence == "low"
    assert "coverage_not_confirmed" in codes(found["NewAPI"][0].limitations)


def test_flagged_events_are_left_out_of_the_next_baseline(lab):
    first = lab.learned()
    lab.job(start=END, days=7)
    at = END + timedelta(days=2, hours=1)
    [event_id] = lab.load(lab.record_at(at, "DeleteObject", "reports/x-1/a"))
    lab.case(
        {"at": (at + timedelta(days=1)).isoformat(), "count": 60, "key": "reports/2026-01-27/{i}"}
    )

    window = {"window_start": START, "window_end": END + timedelta(days=7)}
    [second] = lab.build(**window)
    assert second.version == 2
    assert not any("Delete" in api for api in second.features["values"]["apis"])
    assert second.excluded["NewAPI"] == 1
    assert second.excluded["UnusualRequestFrequency"] > 60
    reads = second.features["frequency"]["s3.amazonaws.com:GetObject"]
    assert reads["weekday:1"]["max"] == 22

    # Thay đổi hợp lệ phải được chấp nhận rõ ràng, có lý do.
    with pytest.raises(ValidationError, match="change_reason"):
        LearningInput(**window, accepted_event_ids=[event_id])
    accepted = {"accepted_event_ids": [event_id], "change_reason": "Dọn tệp cũ"}
    [third] = lab.build(**window, **accepted)
    assert "s3.amazonaws.com:DeleteObject" in third.features["values"]["apis"]

    with pytest.raises(ConflictError, match="covers this period"):
        lab.approve(third)
    lab.session.rollback()
    lab.approve(third, replace_current=True)
    first = lab.session.get(BehavioralProfile, first.id)
    assert (first.status, first.effective_to) == (ProfileStatus.RETIRED, third.effective_from)
    lab.load(lab.record_at(END + timedelta(days=8, hours=1), "DeleteObject", "reports/x-1/a"))
    # Chỉ còn tín hiệu cũ, thuộc thời gian baseline đầu tiên có hiệu lực.
    [old] = lab.behavior()["NewAPI"]
    assert old.evidence["event_id"] == str(event_id)


def test_accepting_a_rule_covers_a_client_upgrade(lab):
    lab.learned()
    lab.job(start=END, days=7, user_agent="aws-cli/3.0")
    options = {"accepted_rules": ["NewClient"], "change_reason": "Nâng cấp CLI"}
    [baseline] = lab.build(window_end=END + timedelta(days=7), **options)
    assert set(baseline.features["values"]["clients"]) == {"aws-cli/2", "aws-cli/3"}


def test_late_event_blocks_approval_then_limits_the_result(lab):
    lab.job()
    [draft] = lab.build()
    late = START + timedelta(days=2, hours=2)
    lab.load(lab.record_at(late, key="reports/x-1/a"))
    with pytest.raises(ConflictError, match="changed"):
        lab.approve(draft)
    lab.session.rollback()

    [draft] = lab.build()
    lab.approve(draft)
    lab.load(
        lab.record_at(late + timedelta(minutes=1), key="reports/x-1/a"),
        lab.record_at(END + timedelta(hours=1), "DeleteObject", "reports/x-1/a"),
    )
    [signal] = lab.behavior()["NewAPI"]
    assert "late_training_events" in codes(signal.limitations)


def test_late_events_after_learning_complete_a_window(lab):
    lab.learned()
    case = {"at": "2026-01-27T01:05:00Z", "count": 20, "key": "reports/2026-01-27/{i}"}
    lab.case(case)
    assert lab.behavior() == {}
    lab.case({**case, "at": "2026-01-27T01:30:00Z"})  # phần còn lại của giờ đó đến sau
    [signal] = lab.behavior()["UnusualRequestFrequency"]
    assert signal.evidence["observed"]["requests"] == 40


def test_workloads_sharing_a_role_have_separate_baselines(lab):
    lab.job()
    lab.job(instance=INSTANCE, user_agent="other/1")
    unresolved, known = sorted(lab.build(), key=lambda b: b.segment != "unresolved")
    assert unresolved.workload_id is None and known.workload_id is not None
    assert set(unresolved.features["values"]["clients"]) == {"aws-cli/2"}
    assert set(known.features["values"]["clients"]) == {"other/1"}
    lab.approve(unresolved)
    lab.approve(known)
    at = END + timedelta(days=1, hours=1)
    lab.load(
        lab.record_at(at, key="reports/x-1/a", instance=INSTANCE),
        lab.record_at(at, key="reports/1/a", user_agent="other/1", instance=INSTANCE),
    )
    found = lab.behavior()
    [client] = found["NewClient"]
    assert client.evidence["observed"]["value"] == "aws-cli/2"
    assert "workload_unresolved" not in codes(client.limitations)


def test_history_is_not_compared_with_itself(lab):
    lab.learned()
    assert not BEHAVIOR & set(lab.analyze())
    assert "events_compared" not in lab.summary
    assert lab.summary["events_in_history"] > 400


def test_reanalysis_is_idempotent_and_retire_clears_signals(lab):
    baseline = lab.learned()
    lab.case(next(c for c in CASES if c["count"] == 60))
    lab.load(lab.record_at(END + timedelta(days=1, hours=1), "DeleteObject", "reports/x-1/a"))
    assert set(lab.behavior()) == {"NewAPI", "NewResource", "UnusualRequestFrequency"}
    lab.analyze()
    assert "records_written" not in lab.summary

    baseline = lab.session.get(BehavioralProfile, baseline.id)
    baseline.status, baseline.effective_to = ProfileStatus.RETIRED, baseline.effective_from
    lab.session.commit()
    found = lab.analyze()
    assert not BEHAVIOR & set(found)
    assert codes(found["InsufficientBaseline"][0].reasons) == {"no_approved_baseline"}
    history = lab.session.scalars(
        select(DetectionSignal.result)
        .where(DetectionSignal.dataset_id == lab.dataset.id, DetectionSignal.rule_id == "NewAPI")
        .order_by(DetectionSignal.input_revision)
    )
    assert [result.value for result in history] == ["match", "no_match"]


def test_learning_input_rules(lab):
    lab.job(days=1)
    now = datetime.now(UTC)
    for bad in (
        {"window_end": START},
        {"window_end": START + timedelta(days=400)},
        {"gaps": [{"start": END, "end": START}]},
        {"accepted_rules": ["InsufficientBaseline"], "change_reason": "x"},
    ):
        with pytest.raises(ValidationError):
            LearningInput(**{"window_start": START, "window_end": END, **bad})
    with pytest.raises(InvalidInputError):
        lab.build(window_start=now - timedelta(days=1), window_end=now + timedelta(days=1))
    with pytest.raises(ConflictError, match="No events"):
        lab.build(window_start=START - timedelta(days=9), window_end=START - timedelta(days=1))


def test_effective_period_cannot_overlap_learning(lab):
    lab.job()
    [baseline] = lab.build()
    with pytest.raises(ConflictError, match="learning period"):
        lab.approve(baseline, effective_from=END - timedelta(days=1))


def test_api(lab, settings):
    lab.job()
    token = "synthetic-admin-token-0123456789abcdef"
    app = create_app(settings.model_copy(update={"api_admin_token": SecretStr(token)}))
    url = f"/api/v1/identities/{lab.identity.id}/baselines"
    body = {"window_start": START.isoformat(), "window_end": END.isoformat()}
    with TestClient(app) as client:
        assert client.post(url, json=body).status_code == 401
        client.headers["Authorization"] = f"Bearer {token}"
        assert client.post(url, json={**body, "status": "approved"}).status_code == 422
        response = client.post(url, json=body)
        assert response.status_code == 201, response.text
        [draft] = response.json()
        assert (draft["status"], draft["segment"]) == ("draft", "unresolved")
        path = f"/api/v1/baselines/{draft['id']}"
        assert client.get(path).json()["features"]["values"]["clients"] == {"aws-cli/2": 450}
        approved = client.post(f"{path}/approve", json={}).json()
        assert (approved["status"], approved["approver_ref"]) == ("approved", "local-admin")
        assert client.post(f"{path}/approve", json={}).status_code == 409
        assert [item["version"] for item in client.get(url).json()] == [1]
        assert client.post(f"{path}/retire").json()["status"] == "retired"
    assert lab.session.scalar(select(BehavioralProfile.id).limit(1))
