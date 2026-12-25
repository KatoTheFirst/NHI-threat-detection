"""Truy cập dữ liệu trong phạm vi một dataset. Nơi gọi quyết định commit."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db.models import Dataset, DataStatus, Identity, RawEvent


def create_dataset(
    session: Session, name: str, data_status: DataStatus, verification_ref: str | None = None
) -> Dataset:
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
