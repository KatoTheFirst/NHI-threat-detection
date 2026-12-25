from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.errors import NotFoundError
from app.db.models import (
    Alert,
    BehavioralProfile,
    BusinessProfile,
    CollectionJob,
    Coverage,
    DataStatus,
    DetectionSignal,
    EventOutcome,
    IamPolicySnapshot,
    Identity,
    NormalizedEvent,
    PolicyType,
    ProfileScope,
    ProfileStatus,
    RawEvent,
    SignalResult,
    Workload,
    alert_signals,
)
from app.repository import DatasetRepository, create_dataset
from app.schemas import IdentityInput, sha256_json

NOW = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)


@pytest.fixture
def identity(repository, synthetic) -> Identity:
    data = IdentityInput.model_validate(synthetic["identity"])
    return repository.get_or_create_identity(**data.model_dump(), name=data.name)


@pytest.fixture
def raw_event(repository, synthetic) -> RawEvent:
    event = synthetic["events"][0]
    return repository.add(
        RawEvent(
            account_id=event["account_id"],
            event_id=event["event_id"],
            occurred_at=datetime.fromisoformat(event["occurred_at"]),
            source=event["source"],
            source_ref=event["source_ref"],
            payload=event["payload"],
            payload_sha256=sha256_json(event["payload"]),
        )
    )


def test_create_and_read_every_record_type(session, repository, identity, raw_event, synthetic):
    """Đi hết chuỗi bản ghi. Giá trị suy luận ở đây do ca kiểm thử đặt, không do thuật toán."""
    job = repository.add(CollectionJob(source="synthetic_fixture"))
    policy = {"Version": "2012-10-17", "Statement": []}
    snapshot = repository.add(
        IamPolicySnapshot(
            identity_id=identity.id,
            collection_job_id=job.id,
            policy_type=PolicyType.INLINE,
            policy_name="synthetic-policy",
            document=policy,
            document_sha256=sha256_json(policy),
            observed_at=NOW,
        )
    )
    workload = repository.add(
        Workload(account_id="111122223333", arn=synthetic["workload_arn"], name="synthetic")
    )
    event = repository.add(
        NormalizedEvent(
            raw_event_id=raw_event.id,
            normalizer_version="test",
            identity_id=identity.id,
            workload_id=workload.id,
            occurred_at=raw_event.occurred_at,
            received_at=raw_event.received_at,
            event_source="s3.amazonaws.com",
            event_name="GetObject",
        )
    )
    business = repository.add(
        BusinessProfile(
            identity_id=identity.id,
            version=1,
            purpose="synthetic",
            scopes=[ProfileScope(action="s3:GetObject", bucket="synthetic-example-bucket")],
        )
    )
    behavioral = repository.add(
        BehavioralProfile(
            identity_id=identity.id,
            segment="unresolved",
            version=1,
            model_version="test",
            window_start=NOW - timedelta(days=1),
            window_end=NOW,
            sample_count=0,
            params={},
            features={},
            learning_input={},
            excluded={},
            content_digest="0" * 64,
        )
    )
    signal = repository.add(
        DetectionSignal(
            normalized_event_id=event.id,
            business_profile_id=business.id,
            behavioral_profile_id=behavioral.id,
            rule_id="test",
            category="context",
            subject_key="test",
            content_digest="0" * 64,
            rule_version="test",
            result=SignalResult.INSUFFICIENT_EVIDENCE,
            reasons=["behavioral_coverage_unknown"],
        )
    )
    alert = repository.add(
        Alert(
            identity_id=identity.id,
            group_key="synthetic",
            title="synthetic",
            classification="insufficient_evidence",
            priority="info",
            engine_version="test",
            content_digest="0" * 64,
            event_count=0,
            evidence={},
            limitations=[],
            recommendations=[],
            first_event_at=event.occurred_at,
            last_event_at=event.occurred_at,
        )
    )
    session.execute(
        alert_signals.insert().values(
            dataset_id=repository.dataset_id, alert_id=alert.id, signal_id=signal.id
        )
    )
    created = [
        identity, raw_event, job, snapshot, workload, event, business, behavioral, signal, alert
    ]  # fmt: skip
    keys = [(type(record), record.id) for record in created]
    session.expunge_all()

    read = {model: repository.get(model, record_id) for model, record_id in keys}

    assert read[Identity].name == "synthetic-report-reader"
    assert read[IamPolicySnapshot].document == policy
    assert read[RawEvent].payload == synthetic["events"][0]["payload"]
    assert read[RawEvent].occurred_at == datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    assert read[RawEvent].received_at.tzinfo is not None
    assert read[BusinessProfile].status is ProfileStatus.DRAFT
    assert [scope.prefix for scope in read[BusinessProfile].scopes] == [""]
    assert [item.id for item in read[Alert].signals] == [signal.id]
    # Chưa có căn cứ thì mặc định là unknown.
    assert read[NormalizedEvent].outcome is EventOutcome.UNKNOWN
    assert read[BehavioralProfile].coverage is Coverage.UNKNOWN
    assert read[CollectionJob].coverage is Coverage.UNKNOWN


def test_identity_is_keyed_by_account_arn_and_unique_id(repository):
    def make(account, path="", unique_id=None):
        arn = f"arn:aws:iam::{account}:role/{path}same-name"
        return repository.get_or_create_identity(account, arn, unique_id, "same-name").id

    first = make("111122223333")
    assert make("111122223333") == first  # gọi lại, kể cả khi unique ID chưa biết
    others = [
        make("444455556666"),
        make("111122223333", path="other/"),
        make("111122223333", unique_id="AROASYNTHETICEXAMPLE1"),
        make("111122223333", unique_id="AROASYNTHETICEXAMPLE2"),  # role bị tạo lại
    ]
    assert len({first, *others}) == 5


def test_reads_do_not_cross_datasets(session, identity):
    other = create_dataset(session, "other-dataset", DataStatus.SYNTHETIC)
    with pytest.raises(NotFoundError):
        DatasetRepository(session, other.id).get(Identity, identity.id)


def test_database_rejects_links_across_datasets(session, identity):
    other = create_dataset(session, "other-dataset", DataStatus.SYNTHETIC)
    with pytest.raises(IntegrityError, match="fk_business_profiles"):
        DatasetRepository(session, other.id).add(
            BusinessProfile(identity_id=identity.id, version=1, purpose="x")
        )


def test_dataset_status_rules(session):
    from app.db.models import Dataset

    dataset = Dataset(name="no-status")
    session.add(dataset)
    session.flush()
    assert dataset.data_status is DataStatus.UNKNOWN

    create_dataset(session, "verified", DataStatus.VERIFIED, "private-evidence-ref")
    for reference in (None, "  "):
        with pytest.raises(IntegrityError, match="verified_needs_ref"), session.begin_nested():
            create_dataset(session, "unproven", DataStatus.VERIFIED, reference)


@pytest.mark.parametrize(
    ("make_record", "constraint"),
    [
        (
            lambda i, e: Identity(
                account_id="444455556666", arn="arn:aws:iam::111122223333:role/x", name="x"
            ),
            "arn_is_role_in_account",
        ),
        (
            lambda i, e: Workload(account_id="111122223333", arn="i-00000000000000001"),
            "arn_is_instance_in_account",
        ),
        (
            lambda i, e: BusinessProfile(
                identity_id=i.id, version=1, purpose="x", status=ProfileStatus.APPROVED
            ),
            "approval_recorded",
        ),
        (
            lambda i, e: BusinessProfile(
                identity_id=i.id,
                version=1,
                purpose="x",
                valid_from=NOW,
                valid_to=NOW - timedelta(1),
            ),
            "valid_range",
        ),
        (
            lambda i, e: Alert(
                group_key="x",
                title="x",
                classification="insufficient_evidence",
                priority="info",
                engine_version="x",
                content_digest="x",
                event_count=0,
                evidence={},
                limitations=[],
                recommendations=[],
                first_event_at=NOW,
                last_event_at=NOW - timedelta(1),
            ),
            "event_range",
        ),
        (
            lambda i, e: CollectionJob(source="x", rejected_count=-1),
            "counts_non_negative",
        ),
    ],
)
def test_database_rejects_invalid_rows(repository, identity, raw_event, make_record, constraint):
    with pytest.raises(IntegrityError, match=constraint):
        repository.add(make_record(identity, raw_event))


@pytest.mark.parametrize("hours", [(8, None), (None, 8), (24, 24), (0, 25)])
def test_scope_hours_must_be_a_valid_pair(repository, identity, hours):
    scope = ProfileScope(action="a", bucket="b", utc_hour_start=hours[0], utc_hour_end=hours[1])
    with pytest.raises(IntegrityError, match="utc_hours"):
        repository.add(
            BusinessProfile(identity_id=identity.id, version=1, purpose="x", scopes=[scope])
        )


def test_signal_without_enough_evidence_needs_a_reason(repository, raw_event):
    event = repository.add(
        NormalizedEvent(
            raw_event_id=raw_event.id,
            normalizer_version="test",
            occurred_at=NOW,
            received_at=NOW,
            event_source="s3.amazonaws.com",
            event_name="GetObject",
        )
    )
    with pytest.raises(IntegrityError, match="reasons_required"):
        repository.add(
            DetectionSignal(
                normalized_event_id=event.id,
                rule_id="test",
                category="context",
                subject_key="test",
                content_digest="0" * 64,
                rule_version="test",
                result=SignalResult.UNKNOWN,
            )
        )
