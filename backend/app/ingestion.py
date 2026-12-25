"""Tiếp nhận sự kiện thô: kiểm tra, chống trùng và thống kê. Nơi gọi quyết định commit."""

import logging
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db.models import CollectionJob, Dataset, JobStatus
from app.repository import DatasetRepository
from app.schemas import RawEventInput, sha256_json

logger = logging.getLogger(__name__)
COUNTERS = ("received", "inserted", "duplicate", "conflict", "rejected")


@dataclass
class IngestTotals:
    """Cộng dồn qua nhiều tệp trong cùng một job."""

    # Thời điểm sự kiện mới nhất đã có trước job, dùng để nhận biết sự kiện đến muộn.
    watermark: datetime | None = None
    counts: Counter = field(default_factory=Counter)
    rejected_reasons: Counter = field(default_factory=Counter)
    categories: Counter = field(default_factory=Counter)
    out_of_order: int = 0
    earliest: datetime | None = None
    latest: datetime | None = None

    def add_inserted(self, event: RawEventInput) -> None:
        self.counts["inserted"] += 1
        category = event.payload.get("eventCategory")
        self.categories[category if category in ("Management", "Data") else "Unknown"] += 1
        self.earliest = min(self.earliest or event.occurred_at, event.occurred_at)
        self.latest = max(self.latest or event.occurred_at, event.occurred_at)
        self.out_of_order += self.watermark is not None and event.occurred_at < self.watermark

    def apply(self, job: CollectionJob) -> None:
        for name in COUNTERS:
            setattr(job, f"{name}_count", self.counts[name])

    def report(self) -> dict[str, Any]:
        """earliest_inserted là mốc mà các phép đánh giá theo cửa sổ cần chạy lại từ đó."""
        return {
            "rejected_reasons": dict(self.rejected_reasons),
            "inserted_by_category": dict(self.categories),
            "out_of_order": self.out_of_order,
            "earliest_inserted": self.earliest and self.earliest.isoformat(),
            "latest_inserted": self.latest and self.latest.isoformat(),
        }


def store_raw_events(
    repository: DatasetRepository, job: CollectionJob, records: Iterable[Any], totals: IngestTotals
) -> None:
    """Ghi các bản ghi và cộng vào totals.

    - duplicate: cùng khóa, cùng nội dung. Bỏ qua.
    - conflict: cùng khóa nhưng khác nội dung. Giữ bản đầu tiên, đếm riêng để người vận hành
      kiểm tra.
    - rejected: không đạt kiểm tra đầu vào.
    """
    for index, record in enumerate(records):
        totals.counts["received"] += 1
        try:
            event = RawEventInput.model_validate(record)
        except ValidationError as error:
            totals.counts["rejected"] += 1
            # Khóa lạ do đầu vào đặt nên chỉ ghi tên trường đã biết và loại lỗi, không ghi giá trị.
            reasons = sorted({_reason(item) for item in error.errors()})
            totals.rejected_reasons.update(reasons)
            logger.warning(
                "raw event rejected",
                extra={"job_id": job.id, "record_index": index, "reasons": reasons},
            )
            continue

        digest = sha256_json(event.payload)
        inserted_id = repository.insert_raw_event(
            {
                **event.model_dump(),
                "payload_sha256": digest,
                "received_at": datetime.now(UTC),
                "collection_job_id": job.id,
            }
        )
        if inserted_id is not None:
            totals.add_inserted(event)
            continue

        existing = repository.find_raw_event(event.account_id, event.event_id)
        same = (existing.payload_sha256, existing.occurred_at) == (digest, event.occurred_at)
        totals.counts["duplicate" if same else "conflict"] += 1
        if not same:
            logger.warning(
                "raw event conflicts with stored event",
                extra={"job_id": job.id, "record_index": index, "raw_event_id": existing.id},
            )


def _reason(error: dict[str, Any]) -> str:
    name = error["loc"][0] if error["loc"] else "record"
    if name not in RawEventInput.model_fields:
        name = "record"
    return f"{name}:{error['type']}"


def ingest_raw_events(
    session: Session, dataset: Dataset, source: str, records: Iterable[Any]
) -> CollectionJob:
    """Ghi một lô có sẵn trong bộ nhớ thành một CollectionJob."""
    repository = DatasetRepository(session, dataset.id)
    job = repository.add(
        CollectionJob(source=source, status=JobStatus.RUNNING, started_at=datetime.now(UTC))
    )
    totals = IngestTotals(watermark=repository.latest_event_time())
    store_raw_events(repository, job, records, totals)
    totals.apply(job)
    job.details = totals.report()
    has_problem = job.rejected_count or job.conflict_count
    job.status = JobStatus.PARTIAL if has_problem else JobStatus.SUCCEEDED
    job.finished_at = datetime.now(UTC)
    session.flush()
    logger.info("raw events ingested", extra={"job_id": job.id, **totals.counts})
    return job
