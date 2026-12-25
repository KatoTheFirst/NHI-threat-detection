"""Chuẩn hóa các raw event chưa có bản của NORMALIZER_VERSION hiện tại.

Tách khỏi bước tiếp nhận: dừng giữa chừng thì lần sau làm tiếp, đổi phiên bản thì làm lại từ raw.
Thứ tự đến của sự kiện không ảnh hưởng kết quả.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.cloudtrail.normalizer import NORMALIZER_VERSION, SessionEvidence, normalize
from app.db.models import NormalizedEvent, RawEvent, StsSession
from app.repository import DatasetRepository

BATCH_SIZE = 500


def normalize_pending(session: Session, dataset_id: uuid.UUID) -> int:
    """Commit sau mỗi lô. Trả số sự kiện đã chuẩn hóa."""
    repository = DatasetRepository(session, dataset_id)
    done = (
        select(NormalizedEvent.id)
        .where(
            NormalizedEvent.raw_event_id == RawEvent.id,
            NormalizedEvent.normalizer_version == NORMALIZER_VERSION,
        )
        .exists()
    )
    query = (
        select(RawEvent)
        .where(RawEvent.dataset_id == dataset_id, ~done)
        .order_by(RawEvent.occurred_at)
        .limit(BATCH_SIZE)
    )
    total = 0
    while batch := session.scalars(query).all():
        for raw in batch:
            _store(repository, raw)
        total += len(batch)
        session.commit()
        session.expunge_all()
    return total


def _store(repository: DatasetRepository, raw: RawEvent) -> None:
    result = normalize(raw.payload)
    links = {"identity_id": None, "session_ref": None, "workload_id": None}
    if result.issuer:
        identity = repository.get_or_create_identity(
            **result.issuer.model_dump(), name=result.issuer.name
        )
        links["identity_id"] = identity.id
        if result.session:
            if arn := result.session.issued_to_instance_arn:
                account_id = arn.split(":")[4]
                links["workload_id"] = repository.get_or_create_workload(account_id, arn).id
            links["session_ref"] = result.session.session_ref
            _store_session(repository, raw, result.session, links)
    repository.session.execute(
        insert(NormalizedEvent)
        .values(
            id=uuid.uuid4(),
            dataset_id=repository.dataset_id,
            raw_event_id=raw.id,
            normalizer_version=NORMALIZER_VERSION,
            occurred_at=raw.occurred_at,
            received_at=raw.received_at,
            **result.fields,
            **links,
        )
        .on_conflict_do_nothing(index_elements=["raw_event_id", "normalizer_version"])
    )


def _store_session(
    repository: DatasetRepository, raw: RawEvent, evidence: SessionEvidence, links: dict
) -> None:
    statement = insert(StsSession).values(
        id=uuid.uuid4(),
        dataset_id=repository.dataset_id,
        session_ref=evidence.session_ref,
        identity_id=links["identity_id"],
        session_created_at=evidence.created_at,
        candidate_instance_id=evidence.candidate_instance_id,
        issued_to_workload_id=links["workload_id"],
        first_event_at=raw.occurred_at,
        last_event_at=raw.occurred_at,
    )
    new = statement.excluded
    repository.session.execute(
        statement.on_conflict_do_update(
            index_elements=["dataset_id", "session_ref"],
            set_={
                # least/greatest để sự kiện đến muộn mở rộng khoảng thời gian đúng chiều.
                "first_event_at": func.least(StsSession.first_event_at, new.first_event_at),
                "last_event_at": func.greatest(StsSession.last_event_at, new.last_event_at),
                "issued_to_workload_id": func.coalesce(
                    StsSession.issued_to_workload_id, new.issued_to_workload_id
                ),
            },
        )
    )
