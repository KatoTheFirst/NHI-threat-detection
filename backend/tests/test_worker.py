import logging
import os
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from botocore.exceptions import NoCredentialsError
from sqlalchemy import func, select, text

from app import collection, runtime_settings, worker
from app.aws.access import AwsError, aws_errors
from app.cloudtrail.inbox import import_inbox
from app.db.models import (
    Alert,
    CollectionJob,
    Dataset,
    DataStatus,
    DetectionRun,
    JobStatus,
    RawEvent,
    WorkerStatus,
)
from app.db.session import build_engine, build_session_factory
from app.detection.runs import is_pending, run_detection
from app.worker import Collector, Processor, backoff, exclusive, is_alive, mark_interrupted
from tests.aws_fakes import log_file
from tests.test_detection_engine import AT, KEY, Lab

OLD = time.time() - 60


@pytest.fixture
def private(make_database):
    """Worker xử lý mọi dataset, nên cần database riêng thay vì database kiểm thử chung."""
    from alembic import command

    from tests.conftest import alembic_config

    with make_database() as settings:
        command.upgrade(alembic_config(settings.database_url), "head")
        engine = build_engine(settings.database_url)
        yield settings, engine, build_session_factory(engine)
        engine.dispose()


def drop(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    os.utime(path, (OLD, OLD))
    return path


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


# Từ tệp log tới cảnh báo


def test_dropped_file_becomes_an_alert_without_any_command(private, trail_records, tmp_path):
    settings, _, factory = private
    settings = settings.model_copy(update={"inbox_dir": tmp_path})
    drop(tmp_path / "dropped", "a.json.gz", log_file(*trail_records))
    processor = Processor(settings, factory)

    assert processor.step() == ("idle", None)
    with factory() as session:
        dataset = session.scalars(select(Dataset)).one()
        assert (dataset.name, dataset.data_status) == ("dropped", DataStatus.UNKNOWN)
        assert count(session, RawEvent) == 2
        alerts = count(session, Alert)
        assert alerts > 0
        assert session.scalars(select(DetectionRun.trigger)).all() == ["worker"]

    # Lượt sau không có gì mới: không job, không lần phát hiện, không cảnh báo nào thêm.
    processor.step()
    with factory() as session:
        assert (count(session, CollectionJob), count(session, DetectionRun)) == (1, 1)
        assert count(session, Alert) == alerts


def test_inbox_reads_each_file_once_and_reports_bad_ones(session, tmp_path, trail_records):
    folder = tmp_path / "inbox-files"
    drop(folder, "good.json", log_file(trail_records[0], compress=False))
    drop(folder, "bad.json", b"not json")
    drop(folder, "notes.txt", b"x")
    drop(tmp_path / "bad name!", "a.json", log_file(trail_records[0]))
    (folder / "copying.json").write_bytes(b"{")  # vừa được ghi, chưa ổn định

    [job] = import_inbox(session, tmp_path, DataStatus.SYNTHETIC)
    assert job.details["files"] == {"processed": 1, "rejected": 1}
    assert import_inbox(session, tmp_path, DataStatus.SYNTHETIC) == []

    # Cùng nội dung ở tệp khác: được đọc nhưng không tạo sự kiện mới.
    drop(folder, "copy.json", log_file(trail_records[0], compress=False))
    [job] = import_inbox(session, tmp_path, DataStatus.SYNTHETIC)
    assert (job.inserted_count, job.duplicate_count) == (0, 1)
    assert import_inbox(session, tmp_path / "missing", DataStatus.SYNTHETIC) == []


def test_detection_runs_only_when_input_changes(committed_dataset, trail_records, tmp_path):
    lab = Lab(*committed_dataset, trail_records[0], tmp_path)
    lab.load(lab.record_at(AT, key=KEY))
    key = lab.dataset.id
    assert is_pending(lab.session, key)
    run_detection(lab.session, lab.dataset, "worker")
    assert not is_pending(lab.session, key)
    lab.load(lab.record_at(AT + timedelta(minutes=1), key=KEY))
    assert is_pending(lab.session, key)
    run_detection(lab.session, lab.dataset, "worker")
    lab.profile({"action": "s3:GetObject", "bucket": "synthetic-example-bucket", "prefix": "x/"})
    assert is_pending(lab.session, key)  # hồ sơ mới cũng là đầu vào


def test_one_broken_dataset_does_not_block_others(private, trail_records, tmp_path, monkeypatch):
    settings, _, factory = private
    settings = settings.model_copy(update={"inbox_dir": tmp_path})
    drop(tmp_path / "a-broken", "a.json", log_file(*trail_records))
    drop(tmp_path / "b-fine", "a.json", log_file(*trail_records))
    calls = []

    def flaky(session, dataset, trigger):
        calls.append(dataset.name)
        if dataset.name == "a-broken":
            raise RuntimeError("SENSITIVE")
        return run_detection(session, dataset, trigger)

    monkeypatch.setattr(worker, "run_detection", flaky)
    processor = Processor(settings, factory)
    assert processor.step() == ("error", "a-broken")
    processor.step()  # đang chờ thử lại, chưa gọi lại ngay
    assert calls == ["a-broken", "b-fine"]


def test_failed_detection_is_recorded(committed_dataset, monkeypatch):
    from app.detection import runs

    session, dataset = committed_dataset

    class Broken:
        def __init__(self, *_):
            pass

        def run(self):
            raise RuntimeError("x")

    monkeypatch.setattr(runs, "DetectionEngine", Broken)
    with pytest.raises(RuntimeError):
        run_detection(session, dataset, "worker")
    run = runs.last_run(session, dataset.id)
    assert (run.status, run.error_code) == (JobStatus.FAILED, "RuntimeError")
    assert is_pending(session, dataset.id)


# Thu thập theo lịch


@pytest.fixture
def collector(private):
    settings, _, factory = private
    changes = {
        "aws_collection_enabled": True,
        "aws_expected_account_id": "111122223333",
        "aws_regions": "us-east-1",
        "cloudtrail_bucket": "synthetic-trail",
    }
    return Collector(settings.model_copy(update=changes), factory)


def age_jobs(factory, delta):
    with factory.begin() as session:
        for job in session.scalars(select(CollectionJob)):
            job.started_at -= delta


def test_unavailable_aws_is_visible_and_retried_with_backoff(collector, monkeypatch, caplog):
    def unavailable(settings):
        with aws_errors("credentials"):
            raise NoCredentialsError()

    monkeypatch.setattr(collection, "open_access", unavailable)
    with caplog.at_level(logging.INFO):
        assert collector.step() == ("idle", None)
    with collector.factory() as session:
        jobs = session.scalars(select(CollectionJob)).all()
        assert {job.source for job in jobs} == {"aws_inventory", "cloudtrail_s3"}
        assert {(job.status, job.error_code) for job in jobs} == {
            (JobStatus.FAILED, "NoCredentialsError")
        }
        assert count(session, RawEvent) == 0

    collector.step()  # chưa tới lúc thử lại
    age_jobs(collector.factory, timedelta(minutes=2))
    collector.step()
    with collector.factory() as session:
        assert count(session, CollectionJob) == 4


def test_schedule_survives_restart(collector, monkeypatch):
    calls = []

    def succeed(source):
        def task(session, settings, name, *_):
            calls.append(source)
            dataset = collection.open_dataset(session, name, DataStatus.UNKNOWN)
            now = datetime.now(UTC)
            job = CollectionJob(
                dataset_id=dataset.id,
                source=source,
                status=JobStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
            session.add(job)
            session.commit()
            return job

        return task

    monkeypatch.setattr(collection, "inventory", succeed("aws_inventory"))
    monkeypatch.setattr(collection, "cloudtrail", succeed("cloudtrail_s3"))
    collector.step()
    Collector(collector.settings, collector.factory).step()  # tiến trình mới
    assert calls == ["aws_inventory", "cloudtrail_s3"]
    age_jobs(collector.factory, timedelta(seconds=901))
    collector.step()
    assert calls[2:] == ["cloudtrail_s3"]  # cấu hình IAM chưa tới lịch


@pytest.mark.parametrize("change", ["env", "dashboard", "demo"])
def test_collection_can_be_switched_off(collector, monkeypatch, change):
    monkeypatch.setattr(collection, "open_access", lambda _: pytest.fail("must not reach AWS"))
    if change == "dashboard":
        with collector.factory.begin() as session:
            runtime_settings.load(session).collection_mode = "offline"
    else:
        update = {"aws_collection_enabled": False} if change == "env" else {"app_mode": "demo"}
        collector.settings = collector.settings.model_copy(update=update)
    assert collector.step() == ("paused", "aws_collection_off")


def test_backoff_grows_and_is_bounded():
    waits = [backoff(n) for n in range(1, 40)]
    assert waits[:3] == [timedelta(minutes=1), timedelta(minutes=2), timedelta(minutes=4)]
    assert max(waits) == timedelta(hours=1)


# Vòng đời


def test_only_one_worker_of_a_role_is_active(private):
    _, engine, _ = private
    with exclusive(engine, "x") as first, exclusive(engine, "x") as second:
        assert (first, second) == (True, False)
        with exclusive(engine, "y") as other:
            assert other
    with exclusive(engine, "x") as again:
        assert again


def test_loop_survives_database_loss_and_stops_on_request(private, monkeypatch):
    settings, engine, factory = private
    monkeypatch.setattr(worker, "RETRY_BASE", timedelta(milliseconds=50))
    role = Processor(settings, factory)
    role.interval = timedelta(milliseconds=20)
    steps = []
    original = role.step

    def step():
        steps.append(1)
        if len(steps) == 2:
            with factory() as session:  # tự cắt kết nối giữa chừng
                session.execute(text("SELECT pg_terminate_backend(pg_backend_pid())"))
        return original()

    role.step = step
    stop = threading.Event()
    thread = threading.Thread(target=worker.run, args=(role, engine, stop))
    thread.start()
    deadline = time.monotonic() + 15
    while len(steps) < 5 and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    thread.join(timeout=10)
    assert not thread.is_alive() and len(steps) >= 5
    with factory() as session:
        assert is_alive(session, "processor")
        session.get(WorkerStatus, "processor").beat_at -= timedelta(minutes=11)
        assert not is_alive(session, "processor")
        assert not is_alive(session, "collector")


def test_interrupted_jobs_are_closed(private):
    _, _, factory = private
    now = datetime.now(UTC)
    with factory() as session:
        dataset = collection.open_dataset(session, "x", DataStatus.UNKNOWN)
        for hours in (2, 0):
            session.add(
                CollectionJob(
                    dataset_id=dataset.id,
                    source="s",
                    status=JobStatus.RUNNING,
                    started_at=now - timedelta(hours=hours),
                )
            )
        session.commit()
        assert mark_interrupted(session) == 1
        codes = session.scalars(select(CollectionJob.error_code)).all()
        assert sorted(codes, key=str) == [None, "interrupted"]


def test_aws_error_reason_is_used_as_job_code(private):
    _, _, factory = private
    with factory() as session:
        job = collection.record_unavailable(session, "x", "s", AwsError("op", "ExpiredToken"))
        assert job.error_code == "ExpiredToken"
