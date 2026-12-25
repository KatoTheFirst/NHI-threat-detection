"""Chuẩn hóa các raw event chưa có bản của NORMALIZER_VERSION hiện tại.

Tách khỏi bước tiếp nhận: dừng giữa chừng thì lần sau làm tiếp, đổi phiên bản thì làm lại từ raw.
Thứ tự đến của sự kiện không ảnh hưởng kết quả.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.cloudtrail.normalizer import NORMALIZER_VERSION, SessionEvidence, normalize
from app.db.models import NormalizedEvent, RawEvent, StsSession
from app.repository import DatasetRepository

BATCH_SIZE = 500
IdentityKey = tuple[str, str, str | None]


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
        _store_batch(repository, batch)
        total += len(batch)
        session.commit()
        session.expunge_all()
    return total


def _store_batch(repository: DatasetRepository, batch: Sequence[RawEvent]) -> None:
    """Tra mỗi role, workload và phiên một lần cho cả lô rồi ghi sự kiện cùng lúc."""
    identities: dict[IdentityKey, uuid.UUID] = {}
    workloads: dict[str, uuid.UUID] = {}
    sessions: dict[str, dict[str, Any]] = {}
    rows = []
    for raw in batch:
        result = normalize(raw.payload)
        links = {"identity_id": None, "session_ref": None, "workload_id": None}
        if issuer := result.issuer:
            key = (issuer.account_id, issuer.arn, issuer.aws_unique_id)
            if key not in identities:
                identities[key] = repository.get_or_create_identity(*key, name=issuer.name).id
            links["identity_id"] = identities[key]
        if issuer and (evidence := result.session):
            if arn := evidence.issued_to_instance_arn:
                if arn not in workloads:
                    account_id = arn.split(":")[4]
                    workloads[arn] = repository.get_or_create_workload(account_id, arn).id
                links["workload_id"] = workloads[arn]
            links["session_ref"] = evidence.session_ref
            _merge_session(sessions, raw, evidence, links)
        rows.append(
            {
                "id": uuid.uuid4(),
                "dataset_id": repository.dataset_id,
                "raw_event_id": raw.id,
                "normalizer_version": NORMALIZER_VERSION,
                "occurred_at": raw.occurred_at,
                "received_at": raw.received_at,
                **result.fields,
                **links,
            }
        )
    if sessions:
        _store_sessions(repository, sessions)
    repository.session.execute(
        insert(NormalizedEvent)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["raw_event_id", "normalizer_version"])
    )


def _merge_session(
    sessions: dict[str, dict[str, Any]], raw: RawEvent, evidence: SessionEvidence, links: dict
) -> None:
    row = sessions.setdefault(
        evidence.session_ref,
        {
            "id": uuid.uuid4(),
            "session_ref": evidence.session_ref,
            "identity_id": links["identity_id"],
            "session_created_at": evidence.created_at,
            "candidate_instance_id": evidence.candidate_instance_id,
            "issued_to_workload_id": None,
            "first_event_at": raw.occurred_at,
            "last_event_at": raw.occurred_at,
        },
    )
    row["first_event_at"] = min(row["first_event_at"], raw.occurred_at)
    row["last_event_at"] = max(row["last_event_at"], raw.occurred_at)
    row["issued_to_workload_id"] = row["issued_to_workload_id"] or links["workload_id"]


def _store_sessions(repository: DatasetRepository, sessions: dict[str, dict[str, Any]]) -> None:
    # Thứ tự cố định để hai tiến trình không khóa chéo nhau.
    rows = [{"dataset_id": repository.dataset_id, **sessions[ref]} for ref in sorted(sessions)]
    statement = insert(StsSession).values(rows)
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
