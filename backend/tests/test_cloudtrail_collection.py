import copy
import json
from datetime import date

import pytest
from botocore.exceptions import IncompleteReadError
from sqlalchemy import func, select

from app.cloudtrail.collector import TrailLocation, collect_from_s3, import_files
from app.cloudtrail.files import InvalidLogFileError, read_log
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import ConfigurationError
from app.db.models import (
    CollectionCheckpoint,
    Coverage,
    Identity,
    JobStatus,
    NormalizedEvent,
    RawEvent,
    StsSession,
)
from app.normalization import normalize_pending
from tests.aws_fakes import ACCOUNT, REGION, body, log_file, stubbed

BUCKET = "synthetic-trail-bucket"
LOCATION = TrailLocation(BUCKET, ACCOUNT, "team/")
PREFIX = f"team/AWSLogs/{ACCOUNT}/CloudTrail/{REGION}/"
DAY = date(2026, 1, 15)


def count(session, dataset, model):
    return session.scalar(select(func.count()).where(model.dataset_id == dataset.id))


def variant(record, number, **changes):
    event = {**copy.deepcopy(record), **changes}
    event["eventID"] = f"00000000-0000-4000-8000-{number:012d}"
    return event


# Import tệp


@pytest.mark.parametrize("compress", [True, False])
def test_import_json_and_gzip(committed_dataset, trail_records, tmp_path, compress):
    session, dataset = committed_dataset
    path = tmp_path / "log"
    path.write_bytes(log_file(*trail_records, compress=compress))

    job = import_files(session, dataset, [path])

    assert job.status is JobStatus.SUCCEEDED
    assert job.coverage is Coverage.UNKNOWN  # tệp hợp lệ không chứng minh log đầy đủ
    assert (job.inserted_count, job.details["normalized"]) == (2, 2)
    assert job.details["inserted_by_category"] == {"Data": 1, "Management": 1}
    raw = session.scalars(select(RawEvent).where(RawEvent.dataset_id == dataset.id)).first()
    assert raw.source == "cloudtrail_file"
    assert raw.source_ref.startswith("file:log@sha256:")
    assert "ASIASYNTHETIC" not in json.dumps(raw.payload)


def test_overlapping_files_do_not_duplicate_events(committed_dataset, trail_records, tmp_path):
    session, dataset = committed_dataset
    one, two = tmp_path / "1.json.gz", tmp_path / "2.json"
    one.write_bytes(log_file(*trail_records))
    two.write_bytes(log_file(trail_records[0], compress=False))
    job = import_files(session, dataset, [one, two])
    assert (job.inserted_count, job.duplicate_count) == (2, 1)
    again = import_files(session, dataset, [one])
    assert (again.inserted_count, again.duplicate_count) == (0, 2)
    assert count(session, dataset, NormalizedEvent) == 2


def test_bad_files_and_records_are_reported(committed_dataset, trail_records, tmp_path):
    session, dataset = committed_dataset
    good, bad = tmp_path / "good", tmp_path / "bad"
    no_account = variant(trail_records[0], 201)
    del no_account["recipientAccountId"]
    good.write_bytes(log_file(trail_records[0], no_account, "junk"))
    bad.write_bytes(b"\x1f\x8bbroken")

    job = import_files(session, dataset, [bad, good, tmp_path / "missing"])

    assert (job.status, job.coverage) == (JobStatus.PARTIAL, Coverage.PARTIAL)
    assert (job.inserted_count, job.rejected_count) == (1, 2)
    assert job.details["file_problems"] == {"invalid_gzip": 1, "FileNotFoundError": 1}
    assert job.details["rejected_reasons"]["account_id:string_type"] == 1


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"", "invalid_json"),
        (b"\xff\xfe\x00", "invalid_json"),
        (b"[" * 200_000, "invalid_json"),
        (b"[]", "missing_records"),
        (b'{"Records": {}}', "missing_records"),
        (log_file()[:-6], "invalid_gzip"),
    ],
)
def test_unreadable_log(data, reason):
    with pytest.raises(InvalidLogFileError) as caught:
        read_log(data)
    assert caught.value.reason == reason


def test_decompression_is_bounded(monkeypatch):
    monkeypatch.setattr("app.cloudtrail.files.MAX_UNCOMPRESSED_BYTES", 1000)
    with pytest.raises(InvalidLogFileError, match="too_large"):
        read_log(log_file("x" * 5000))


# Thứ tự và phiên


def test_late_events_extend_session_and_are_reported(committed_dataset, trail_records, tmp_path):
    session, dataset = committed_dataset
    record = trail_records[0]
    path = tmp_path / "log"
    path.write_bytes(log_file(variant(record, 301, eventTime="2026-01-15T10:00:00Z")))
    assert import_files(session, dataset, [path]).details["out_of_order"] == 0
    path.write_bytes(
        log_file(
            variant(record, 302, eventTime="2026-01-15T11:00:00Z"),
            variant(record, 303, eventTime="2026-01-15T08:00:00Z"),
        )
    )
    job = import_files(session, dataset, [path])

    assert job.details["out_of_order"] == 1
    assert job.details["earliest_inserted"] == "2026-01-15T08:00:00+00:00"
    [sts] = session.scalars(select(StsSession).where(StsSession.dataset_id == dataset.id))
    assert (sts.first_event_at.hour, sts.last_event_at.hour) == (8, 11)
    assert sts.issued_to_workload_id is None
    assert sts.candidate_instance_id == "i-00000000000000001"
    assert count(session, dataset, Identity) == 1


def test_normalization_resumes_and_is_idempotent(committed_dataset, trail_records, tmp_path):
    session, dataset = committed_dataset
    path = tmp_path / "log"
    path.write_bytes(log_file(*trail_records))
    import_files(session, dataset, [path])
    assert normalize_pending(session, dataset.id) == 0

    event = session.scalars(
        select(NormalizedEvent).where(NormalizedEvent.dataset_id == dataset.id)
    ).first()
    session.delete(event)
    session.commit()
    assert normalize_pending(session, dataset.id) == 1
    assert event.normalizer_version == NORMALIZER_VERSION


# Thu thập từ S3


def item(name, etag="e1", size=100, day=DAY):
    return {"Key": f"{PREFIX}{day:%Y/%m/%d}/{name}", "ETag": f'"{etag}"', "Size": size}


def add_day(stubber, day, contents=()):
    params = {"Bucket": BUCKET, "Prefix": f"{PREFIX}{day:%Y/%m/%d}/"}
    response = {"Contents": list(contents), "IsTruncated": False}
    stubber.add_response("list_objects_v2", response, params)


def add_object(stubber, entry, data):
    params = {"Bucket": BUCKET, "Key": entry["Key"], "IfMatch": entry["ETag"]}
    stubber.add_response("get_object", {"Body": body(data)}, params)


@pytest.fixture
def s3():
    client, stubber = stubbed("s3")
    yield client, stubber
    stubber.assert_no_pending_responses()


def collect(committed_dataset, client, **options):
    session, dataset = committed_dataset
    options = {"today": DAY, "lookback_days": 1, **options}
    return collect_from_s3(session, dataset, client, LOCATION, [REGION], **options)


def resume_date(committed_dataset):
    session, dataset = committed_dataset
    return session.scalar(
        select(CollectionCheckpoint.resume_date).where(
            CollectionCheckpoint.dataset_id == dataset.id
        )
    )


def test_s3_pages_checkpoint_and_late_file(committed_dataset, trail_records, s3):
    client, stubber = s3
    one, two = item("1.json.gz"), item("2.json.gz")
    # Đối tượng của trang một được đọc trước khi xin trang hai.
    listing = {"Bucket": BUCKET, "Prefix": f"{PREFIX}2026/01/15/"}
    stubber.add_response(
        "list_objects_v2",
        {
            "Contents": [one, item("ignored.txt")],
            "IsTruncated": True,
            "NextContinuationToken": "t1",
        },
        listing,
    )
    add_object(stubber, one, log_file(trail_records[0]))
    stubber.add_response(
        "list_objects_v2",
        {"Contents": [two], "IsTruncated": False},
        {**listing, "ContinuationToken": "t1"},
    )
    add_object(stubber, two, log_file(*trail_records))

    job = collect(committed_dataset, client, since=DAY)
    assert job.status is JobStatus.SUCCEEDED
    assert (job.inserted_count, job.duplicate_count) == (2, 1)
    assert job.details["files"] == {"processed": 2, "skipped": 0}
    assert resume_date(committed_dataset) == DAY

    # Lần sau: lùi một ngày, gặp tệp đến muộn, bỏ qua tệp đã xử lý.
    before = date(2026, 1, 14)
    late = item("late.json.gz", day=before)
    add_day(stubber, before, [late])
    add_object(
        stubber, late, log_file(variant(trail_records[0], 401, eventTime="2026-01-14T23:00:00Z"))
    )
    add_day(stubber, DAY, [one, two])
    job = collect(committed_dataset, client)
    assert job.details["files"] == {"processed": 1, "skipped": 2}
    assert job.details["out_of_order"] == 1


def test_first_collection_requires_start_date(committed_dataset, s3):
    with pytest.raises(ConfigurationError, match="since"):
        collect(committed_dataset, s3[0])


def test_failed_object_holds_checkpoint_until_it_succeeds(committed_dataset, trail_records, s3):
    client, stubber = s3
    before = date(2026, 1, 14)
    broken, good = item("a.json.gz", day=before), item("b.json.gz")
    add_day(stubber, before, [broken])
    stubber.add_client_error("get_object", "InternalError", http_status_code=500)
    add_day(stubber, DAY, [good])
    add_object(stubber, good, log_file(trail_records[0]))
    job = collect(committed_dataset, client, since=before)
    assert (job.status, job.coverage) == (JobStatus.PARTIAL, Coverage.PARTIAL)
    assert job.inserted_count == 1
    assert resume_date(committed_dataset) == before

    add_day(stubber, date(2026, 1, 13))
    add_day(stubber, before, [broken])
    add_object(stubber, broken, log_file(trail_records[1]))
    add_day(stubber, DAY, [good])
    job = collect(committed_dataset, client)
    assert (job.status, job.inserted_count) == (JobStatus.SUCCEEDED, 1)
    assert resume_date(committed_dataset) == DAY


def test_corrupt_object_is_rejected_once(committed_dataset, s3):
    client, stubber = s3
    bad = item("bad.json.gz")
    add_day(stubber, DAY, [bad, item("huge.json.gz", size=10**12)])
    add_object(stubber, bad, b"not a log")
    job = collect(committed_dataset, client, since=DAY)
    assert job.details["file_problems"] == {"invalid_json": 1, "too_large": 1}
    assert job.coverage is Coverage.PARTIAL
    assert resume_date(committed_dataset) == DAY

    add_day(stubber, date(2026, 1, 14))
    add_day(stubber, DAY, [bad])
    assert collect(committed_dataset, client).details["files"] == {"skipped": 1}


def test_denied_access_stops_early(committed_dataset, s3):
    client, stubber = s3
    add_day(stubber, DAY, [item(f"{i}.json.gz") for i in range(10)])
    for _ in range(3):
        stubber.add_client_error("get_object", "AccessDenied", http_status_code=403)
    job = collect(committed_dataset, client, since=DAY)
    assert (job.status, job.error_code) == (JobStatus.FAILED, "AccessDenied")


def test_interrupted_download_is_retried(committed_dataset, trail_records, s3):
    client, stubber = s3
    entry = item("1.json.gz")

    class Broken:
        def read(self):
            raise IncompleteReadError(actual_bytes=1, expected_bytes=2)

    add_day(stubber, DAY, [entry])
    stubber.add_response("get_object", {"Body": Broken()})
    add_object(stubber, entry, log_file(trail_records[0]))
    assert collect(committed_dataset, client, since=DAY).inserted_count == 1


def test_organization_trail_prefix():
    location = TrailLocation(BUCKET, ACCOUNT, "", "o-exampleorg1")
    expected = f"AWSLogs/o-exampleorg1/{ACCOUNT}/CloudTrail/{REGION}/"
    assert location.region_prefix(REGION) == expected
