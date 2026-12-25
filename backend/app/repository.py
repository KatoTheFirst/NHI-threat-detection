"""Truy cập dữ liệu trong phạm vi một dataset. Nơi gọi quyết định commit."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db.models import (
    Dataset,
    DataStatus,
    IamPolicySnapshot,
    Identity,
    RawEvent,
    Workload,
    WorkloadSnapshot,
)
from app.modes import require_allowed


def create_dataset(
    session: Session, name: str, data_status: DataStatus, verification_ref: str | None = None
) -> Dataset:
    require_allowed(session, data_status)
    dataset = Dataset(name=name, data_status=data_status, verification_ref=verification_ref)
    session.add(dataset)
    session.flush()
    return dataset


class DatasetRepository:
    """Mọi thao tác đều gắn dataset_id, nên không thể vô tình đọc chéo nguồn dữ liệu."""

    def __init__(self, session: Session, dataset_id: uuid.UUID) -> None:
        self.session = session
        self.dataset_id = dataset_id

    def add[T](self, record: T) -> T:
        record.dataset_id = self.dataset_id
        self.session.add(record)
        self.session.flush()
        return record

    def get[T](self, model: type[T], record_id: uuid.UUID) -> T:
        record = self.session.scalar(
            select(model).where(model.dataset_id == self.dataset_id, model.id == record_id)
        )
        if record is None:
            raise NotFoundError(f"{model.__name__} not found")
        return record

    def insert_raw_event(self, values: dict[str, Any]) -> uuid.UUID | None:
        """Chèn nguyên tử. Trả None nếu khóa (dataset, account, event ID) đã tồn tại."""
        return self.session.scalar(
            insert(RawEvent)
            .values(id=uuid.uuid4(), dataset_id=self.dataset_id, **values)
            .on_conflict_do_nothing(constraint="uq_raw_events_dedup")
            .returning(RawEvent.id)
        )

    def find_raw_event(self, account_id: str, event_id: uuid.UUID) -> RawEvent | None:
        return self.session.scalar(
            select(RawEvent).where(
                RawEvent.dataset_id == self.dataset_id,
                RawEvent.account_id == account_id,
                RawEvent.event_id == event_id,
            )
        )

    def get_or_create_identity(
        self, account_id: str, arn: str, aws_unique_id: str | None, name: str
    ) -> Identity:
        key = {"account_id": account_id, "arn": arn, "aws_unique_id": aws_unique_id}
        self.session.execute(
            insert(Identity)
            .values(id=uuid.uuid4(), dataset_id=self.dataset_id, name=name, **key)
            .on_conflict_do_nothing()
        )
        return self.session.scalars(
            select(Identity).where(
                Identity.dataset_id == self.dataset_id,
                Identity.account_id == account_id,
                Identity.arn == arn,
                Identity.aws_unique_id.is_not_distinct_from(aws_unique_id),
            )
        ).one()

    def get_or_create_workload(self, account_id: str, arn: str) -> Workload:
        self.session.execute(
            insert(Workload)
            .values(id=uuid.uuid4(), dataset_id=self.dataset_id, account_id=account_id, arn=arn)
            .on_conflict_do_nothing()
        )
        return self.session.scalars(
            select(Workload).where(
                Workload.dataset_id == self.dataset_id,
                Workload.account_id == account_id,
                Workload.arn == arn,
            )
        ).one()

    def workloads_observed_with_role(
        self, identity_id: uuid.UUID, job_id: uuid.UUID
    ) -> list[Workload]:
        """Mọi workload dùng role trong một lần chụp. Nhiều kết quả là bình thường."""
        return list(
            self.session.scalars(
                select(Workload)
                .join(WorkloadSnapshot, WorkloadSnapshot.workload_id == Workload.id)
                .where(
                    WorkloadSnapshot.dataset_id == self.dataset_id,
                    WorkloadSnapshot.identity_id == identity_id,
                    WorkloadSnapshot.collection_job_id == job_id,
                )
                .order_by(Workload.arn)
            )
        )

    def find_identities(self, arn: str, aws_unique_id: str | None = None) -> list[Identity]:
        query = select(Identity).where(Identity.dataset_id == self.dataset_id, Identity.arn == arn)
        if aws_unique_id:
            query = query.where(Identity.aws_unique_id == aws_unique_id)
        return list(self.session.scalars(query))

    def policy_job(self, identity_id: uuid.UUID, at: datetime) -> tuple[uuid.UUID, datetime] | None:
        """Lần chụp policy gần nhất trước hoặc đúng `at`. Nếu không có thì lần đầu tiên sau đó."""
        snapshot = IamPolicySnapshot
        query = select(snapshot.collection_job_id, snapshot.observed_at).where(
            snapshot.dataset_id == self.dataset_id, snapshot.identity_id == identity_id
        )
        before = query.where(snapshot.observed_at <= at).order_by(snapshot.observed_at.desc())
        after = query.where(snapshot.observed_at > at).order_by(snapshot.observed_at)
        for candidate in (before, after):
            if row := self.session.execute(candidate.limit(1)).first():
                return row[0], row[1]
        return None

    def policy_times(self, identity_id: uuid.UUID) -> list[datetime]:
        """Thời điểm của mọi lần chụp policy, tăng dần."""
        snapshot = IamPolicySnapshot
        return list(
            self.session.scalars(
                select(snapshot.observed_at)
                .where(snapshot.dataset_id == self.dataset_id, snapshot.identity_id == identity_id)
                .distinct()
                .order_by(snapshot.observed_at)
            )
        )

    def policies_in_job(
        self, identity_id: uuid.UUID, job_id: uuid.UUID | None
    ) -> list[IamPolicySnapshot]:
        snapshot = IamPolicySnapshot
        return list(
            self.session.scalars(
                select(snapshot)
                .where(
                    snapshot.dataset_id == self.dataset_id,
                    snapshot.identity_id == identity_id,
                    snapshot.collection_job_id.is_not_distinct_from(job_id),
                )
                .order_by(snapshot.policy_type, snapshot.policy_name, snapshot.policy_arn)
            )
        )

    def latest_event_time(self) -> datetime | None:
        return self.session.scalar(
            select(func.max(RawEvent.occurred_at)).where(RawEvent.dataset_id == self.dataset_id)
        )
