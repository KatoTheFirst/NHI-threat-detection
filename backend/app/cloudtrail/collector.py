"""Thu thập log CloudTrail từ tệp cục bộ hoặc S3 bucket của trail.

Commit sau mỗi tệp: dừng giữa chừng chỉ phải đọc lại tệp đang dở. Tệp S3 đã xử lý được ghi vào
collected_objects nên không đọc lại. Sự kiện trùng giữa các tệp do khóa của raw_events chặn.
"""

import hashlib
import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from botocore.exceptions import IncompleteReadError, ReadTimeoutError, ResponseStreamingError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.aws.access import AwsError, aws_errors
from app.cloudtrail.files import MAX_FILE_BYTES, InvalidLogFileError, read_log, to_raw_event
from app.core.errors import ConfigurationError
from app.db.models import (
    CollectedObject,
    CollectionCheckpoint,
    CollectionJob,
    Coverage,
    Dataset,
    JobStatus,
    ObjectStatus,
)
from app.ingestion import IngestTotals, store_raw_events
from app.normalization import normalize_pending
from app.repository import DatasetRepository

logger = logging.getLogger(__name__)
FILE_SOURCE = "cloudtrail_file"
S3_SOURCE = "cloudtrail_s3"
INBOX_BUCKET = "inbox"  # tên nội bộ, không phải bucket S3
BODY_READ_ATTEMPTS = 3
MAX_CONSECUTIVE_FAILURES = 3


@dataclass(frozen=True)
class TrailLocation:
    bucket: str
    account_id: str
    prefix: str = ""
    organization_id: str | None = None

    def region_prefix(self, region: str) -> str:
        """Bố cục khóa CloudTrail công bố, kết thúc trước phần YYYY/MM/DD."""
        parts = [self.prefix.strip("/"), "AWSLogs", self.organization_id, self.account_id]
        return "/".join([*filter(None, parts), "CloudTrail", region]) + "/"


class _Run:
    """Trạng thái chung của một lần thu thập."""

    def __init__(self, session: Session, dataset: Dataset, source: str) -> None:
        self.session = session
        self.repository = DatasetRepository(session, dataset.id)
        self.totals = IngestTotals(watermark=self.repository.latest_event_time())
        self.files: Counter = Counter()
        self.problems: Counter = Counter()
        self.job = self.repository.add(
            CollectionJob(source=source, status=JobStatus.RUNNING, started_at=datetime.now(UTC))
        )
        session.commit()

    def store(self, data: bytes, source: str, reference: str) -> None:
        """Ghi sự kiện của một tệp, chưa commit."""
        records = read_log(data)
        store_raw_events(
            self.repository,
            self.job,
            (to_raw_event(r, source, f"{reference}#{i}") for i, r in enumerate(records)),
            self.totals,
        )

    def mark(
        self, bucket: str, key: str, etag: str, status: ObjectStatus, reason: str | None
    ) -> None:
        """Ghi tệp đã xử lý, cùng transaction với sự kiện của nó."""
        self.session.execute(
            insert(CollectedObject)
            .values(
                dataset_id=self.repository.dataset_id,
                collection_job_id=self.job.id,
                bucket=bucket,
                object_key=key,
                etag=etag,
                status=status,
                reason=reason,
            )
            .on_conflict_do_nothing()
        )

    def finish(self, extra: dict[str, Any] | None = None) -> CollectionJob:
        normalized = normalize_pending(self.session, self.repository.dataset_id)
        job = self.repository.get(CollectionJob, self.job.id)
        self.totals.apply(job)
        job.details = {
            **self.totals.report(),
            "files": dict(self.files),
            "file_problems": dict(self.problems),
            "normalized": normalized,
            **(extra or {}),
        }
        broken = self.files["failed"] + self.files["rejected"]
        # Không có lỗi vẫn chỉ là unknown: log không cho biết selector có bật đủ hay không.
        incomplete = broken or job.rejected_count
        job.coverage = Coverage.PARTIAL if incomplete else Coverage.UNKNOWN
        if self.problems and not self.files["processed"] and not self.files["skipped"]:
            job.status = JobStatus.FAILED
            job.error_code = self.problems.most_common(1)[0][0][:64]
        elif self.problems or job.rejected_count or job.conflict_count:
            job.status = JobStatus.PARTIAL
        else:
            job.status = JobStatus.SUCCEEDED
        job.finished_at = datetime.now(UTC)
        self.session.commit()
        logger.info(
            "cloudtrail collection finished",
            extra={"job_id": job.id, "status": job.status, **self.totals.counts},
        )
        return job

    def abort(self) -> None:
        """Lỗi ngoài dự kiến: giữ các tệp đã commit và đánh dấu job hỏng."""
        self.session.rollback()
        job = self.repository.get(CollectionJob, self.job.id)
        job.status, job.coverage = JobStatus.FAILED, Coverage.PARTIAL
        job.error_code, job.finished_at = "internal_error", datetime.now(UTC)
        self.session.commit()


def import_files(
    session: Session,
    dataset: Dataset,
    paths: Iterable[Path],
    tracked: Mapping[Path, tuple[str, str]] | None = None,
) -> CollectionJob:
    """tracked: (khóa, dấu vết) của tệp trong inbox, ghi lại để lần sau không đọc nữa."""
    run = _Run(session, dataset, FILE_SOURCE)
    try:
        for path in paths:
            status, reason = ObjectStatus.PROCESSED, None
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    raise InvalidLogFileError("too_large")
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()[:16]
                run.store(data, FILE_SOURCE, f"file:{path.name}@sha256:{digest}")
            except InvalidLogFileError as error:
                status, reason = ObjectStatus.REJECTED, error.reason
                run.files["rejected"] += 1
                run.problems[reason] += 1
            except OSError as error:
                status, reason = ObjectStatus.REJECTED, type(error).__name__
                run.files["failed"] += 1
                run.problems[reason] += 1
            else:
                run.files["processed"] += 1
            if tracked:
                key, etag = tracked[path]
                run.mark(INBOX_BUCKET, key, etag, status, reason)
            session.commit()
        return run.finish()
    except Exception:
        run.abort()
        raise


def collect_from_s3(
    session: Session,
    dataset: Dataset,
    client,
    location: TrailLocation,
    regions: list[str],
    since: date | None = None,
    lookback_days: int = 2,
    today: date | None = None,
) -> CollectionJob:
    """Đọc log từ ngày của checkpoint lùi lại lookback_days cho tới hôm nay (UTC)."""
    today = today or datetime.now(UTC).date()
    starts = {}
    for region in regions:
        checkpoint = _checkpoint(session, dataset, location, region)
        resume = checkpoint.resume_date - timedelta(days=lookback_days) if checkpoint else None
        # Lấy ngày sớm hơn để since không tạo khoảng trống so với checkpoint.
        candidates = [day for day in (since, resume) if day is not None]
        if not candidates:
            raise ConfigurationError("First collection needs a start date (--since)")
        starts[region] = min(candidates)

    run = _Run(session, dataset, S3_SOURCE)
    try:
        report = {}
        for region, start in starts.items():
            resume_date = _collect_region(run, client, location, region, start, today)
            _save_checkpoint(session, dataset, location, region, resume_date)
            session.commit()
            report[region] = {"from": start.isoformat(), "resume_date": resume_date.isoformat()}
        return run.finish({"regions": report, "lookback_days": lookback_days})
    except Exception:
        run.abort()
        raise


def _collect_region(
    run: _Run, client, location: TrailLocation, region: str, start: date, today: date
) -> date:
    """Trả ngày cần bắt đầu lại: ngày sớm nhất còn lỗi, hoặc hôm nay nếu không lỗi."""
    first_failed: date | None = None
    failures = 0
    day = start
    while day <= today:
        prefix = f"{location.region_prefix(region)}{day:%Y/%m/%d}/"
        try:
            for page in _list_pages(client, location.bucket, prefix):
                for item in _unprocessed(run, location.bucket, page):
                    try:
                        _collect_object(run, client, location.bucket, item)
                        failures = 0
                    except AwsError as error:
                        _record_failure(run, error)
                        first_failed = first_failed or day
                        failures += 1
                        if failures >= MAX_CONSECUTIVE_FAILURES:
                            return first_failed  # lỗi hệ thống như mất quyền, gọi tiếp vô ích
        except AwsError as error:
            _record_failure(run, error)
            return first_failed or day
        day += timedelta(days=1)
    return first_failed or today


def _record_failure(run: _Run, error: AwsError) -> None:
    run.files["failed"] += 1
    run.problems[error.reason] += 1
    logger.warning("s3 read failed", extra={"job_id": run.job.id, "error": error.message})


def _list_pages(client, bucket: str, prefix: str) -> Iterable[list[dict]]:
    with aws_errors("s3:ListObjectsV2"):
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            yield page.get("Contents", [])


def _unprocessed(run: _Run, bucket: str, page: list[dict]) -> list[dict]:
    logs = [item for item in page if item["Key"].endswith((".json.gz", ".json"))]
    done = {
        (key, etag)
        for key, etag in run.session.execute(
            select(CollectedObject.object_key, CollectedObject.etag).where(
                CollectedObject.dataset_id == run.repository.dataset_id,
                CollectedObject.bucket == bucket,
                CollectedObject.object_key.in_([item["Key"] for item in logs]),
            )
        )
    }
    todo = [item for item in logs if (item["Key"], item["ETag"].strip('"')) not in done]
    run.files["skipped"] += len(logs) - len(todo)
    return todo


def _collect_object(run: _Run, client, bucket: str, item: dict) -> None:
    key, status, reason = item["Key"], ObjectStatus.PROCESSED, None
    try:
        if item["Size"] > MAX_FILE_BYTES:
            raise InvalidLogFileError("too_large")
        run.store(_read_object(client, bucket, item), S3_SOURCE, f"s3://{bucket}/{key}")
    except InvalidLogFileError as error:
        status, reason = ObjectStatus.REJECTED, error.reason
        run.problems[reason] += 1
    run.mark(bucket, key, item["ETag"].strip('"'), status, reason)
    run.session.commit()
    run.files[status.value] += 1


def _read_object(client, bucket: str, item: dict) -> bytes:
    """Boto3 không thử lại khi đứt giữa lúc đọc thân phản hồi, nên thử lại ở đây."""
    with aws_errors("s3:GetObject"):
        for attempt in range(1, BODY_READ_ATTEMPTS + 1):
            try:
                response = client.get_object(Bucket=bucket, Key=item["Key"], IfMatch=item["ETag"])
                return response["Body"].read()
            except (IncompleteReadError, ReadTimeoutError, ResponseStreamingError):
                if attempt == BODY_READ_ATTEMPTS:
                    raise
    raise AssertionError("unreachable")


def _checkpoint(
    session: Session, dataset: Dataset, location: TrailLocation, region: str
) -> CollectionCheckpoint | None:
    return session.scalar(
        select(CollectionCheckpoint).where(
            CollectionCheckpoint.dataset_id == dataset.id,
            CollectionCheckpoint.bucket == location.bucket,
            CollectionCheckpoint.prefix == location.region_prefix(region),
        )
    )


def _save_checkpoint(
    session: Session, dataset: Dataset, location: TrailLocation, region: str, resume_date: date
) -> None:
    values = {"resume_date": resume_date, "updated_at": datetime.now(UTC)}
    session.execute(
        insert(CollectionCheckpoint)
        .values(
            dataset_id=dataset.id,
            bucket=location.bucket,
            prefix=location.region_prefix(region),
            **values,
        )
        .on_conflict_do_update(index_elements=["dataset_id", "bucket", "prefix"], set_=values)
    )
