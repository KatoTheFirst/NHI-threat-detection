import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, ForeignKeyConstraint, MetaData, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict: JSONB,
        list: JSONB,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DatasetScoped:
    """Mọi bản ghi nghiệp vụ thuộc đúng một dataset và thừa hưởng data_status của dataset đó."""

    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id"))


def str_enum(enum: type[StrEnum], name: str) -> Enum:
    """Lưu enum dạng chuỗi kèm CHECK, dễ đổi hơn kiểu ENUM riêng của PostgreSQL."""
    return Enum(
        enum,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda members: [member.value for member in members],
    )


def dataset_fk(column: str, target_table: str) -> ForeignKeyConstraint:
    """Khóa ngoại ghép (dataset_id, column): database từ chối liên kết chéo dataset."""
    return ForeignKeyConstraint(
        ["dataset_id", column], [f"{target_table}.dataset_id", f"{target_table}.id"]
    )


Sha256 = String(64)
AccountId = String(12)
