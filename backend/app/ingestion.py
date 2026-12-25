"""Tiếp nhận một lô sự kiện thô: kiểm tra, chống trùng và thống kê.

Chưa đọc AWS và chưa chuẩn hóa. Nơi gọi truyền dữ liệu vào và quyết định commit.
"""

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db.models import CollectionJob, Dataset, JobStatus
from app.repository import DatasetRepository
from app.schemas import RawEventInput, sha256_json

logger = logging.getLogger(__name__)


def ingest_raw_events(
    session: Session, dataset: Dataset, source: str, records: Iterable[Any]
) -> CollectionJob:
    """Ghi lô sự kiện và trả CollectionJob chứa số lượng từng loại.

    - duplicate: cùng khóa, cùng nội dung. Bỏ qua.
    - conflict: cùng khóa nhưng khác nội dung. Giữ bản đầu tiên, đếm riêng để người vận hành
      kiểm tra.
    - rejected: không đạt kiểm tra đầu vào.
    """
    repository = DatasetRepository(session, dataset.id)
    job = repository.add(
        CollectionJob(source=source, status=JobStatus.RUNNING, started_at=datetime.now(UTC))
    )
    counts = {"received": 0, "inserted": 0, "duplicate": 0, "conflict": 0, "rejected": 0}

    for index, record in enumerate(records):
        counts["received"] += 1
        try:
            event = RawEventInput.model_validate(record)
        except ValidationError as error:
            counts["rejected"] += 1
            logger.warning(
                "raw event rejected",
                extra={
                    "job_id": job.id,
                    "record_index": index,
                    # Khóa lạ do đầu vào đặt nên chỉ ghi loại lỗi, không ghi giá trị.
                    "error_types": sorted({item["type"] for item in error.errors()}),
                },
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
            counts["inserted"] += 1
            continue

        existing = repository.find_raw_event(event.account_id, event.event_id)
        same = (existing.payload_sha256, existing.occurred_at) == (digest, event.occurred_at)
        counts["duplicate" if same else "conflict"] += 1
        if not same:
            logger.warning(
                "raw event conflicts with stored event",
                extra={"job_id": job.id, "record_index": index, "raw_event_id": existing.id},
            )

    for name, count in counts.items():
        setattr(job, f"{name}_count", count)
    has_problem = counts["rejected"] or counts["conflict"]
    job.status = JobStatus.PARTIAL if has_problem else JobStatus.SUCCEEDED
    job.finished_at = datetime.now(UTC)
    session.flush()
    logger.info("raw events ingested", extra={"job_id": job.id, **counts})
    return job
