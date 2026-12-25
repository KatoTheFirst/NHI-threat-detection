"""Các tác vụ đọc AWS dùng chung cho dòng lệnh và worker."""

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aws.access import AwsAccess, AwsError, open_access
from app.cloudtrail.collector import S3_SOURCE, TrailLocation, collect_from_s3
from app.core.config import Settings
from app.core.errors import AppError, ConfigurationError
from app.db.models import CollectionJob, Coverage, Dataset, DataStatus, JobStatus
from app.inventory import SOURCE as INVENTORY_SOURCE
from app.inventory import collect_inventory
from app.repository import DatasetRepository, create_dataset
from app.runtime_settings import aws_allowed

__all__ = ["INVENTORY_SOURCE", "S3_SOURCE"]


def open_dataset(session: Session, name: str, status: DataStatus) -> Dataset:
    """Tạo dataset nếu chưa có. Không trộn dữ liệu khác trạng thái vào cùng dataset."""
    dataset = session.scalar(select(Dataset).where(Dataset.name == name))
    if dataset is None:
        dataset = create_dataset(session, name, status)
        session.commit()
    if dataset.data_status is not status:
        raise ConfigurationError(f"Dataset is {dataset.data_status}, expected {status}")
    return dataset


def open_aws(session: Session, settings: Settings) -> AwsAccess:
    if settings.app_mode == "demo":
        raise ConfigurationError("AWS collection is not available in demo mode")
    if settings.aws_collection_enabled and not aws_allowed(session, settings):
        raise ConfigurationError("AWS collection is set to offline in the dashboard settings")
    return open_access(settings)


def inventory(session: Session, settings: Settings, dataset_name: str) -> CollectionJob:
    access = open_aws(session, settings)
    dataset = open_dataset(session, dataset_name, DataStatus.UNKNOWN)
    return collect_inventory(
        session, dataset, access.client, access.partition, settings.region_list
    )


def cloudtrail(
    session: Session,
    settings: Settings,
    dataset_name: str,
    since: date | None = None,
    lookback_days: int = 2,
) -> CollectionJob:
    if not settings.cloudtrail_bucket:
        raise ConfigurationError("CLOUDTRAIL_BUCKET is required")
    access = open_aws(session, settings)
    dataset = open_dataset(session, dataset_name, DataStatus.UNKNOWN)
    location = TrailLocation(
        settings.cloudtrail_bucket,
        access.account_id,
        settings.cloudtrail_prefix,
        settings.cloudtrail_organization_id,
    )
    client = access.client("s3", settings.cloudtrail_bucket_region)
    return collect_from_s3(
        session, dataset, client, location, settings.region_list, since, lookback_days
    )


def record_unavailable(session: Session, name: str, source: str, error: AppError) -> CollectionJob:
    """Ghi lần thu thập không mở được kết nối, để dashboard thấy lỗi thay vì im lặng."""
    session.rollback()
    now = datetime.now(UTC)
    reason = error.reason if isinstance(error, AwsError) else error.code
    job = DatasetRepository(session, open_dataset(session, name, DataStatus.UNKNOWN).id).add(
        CollectionJob(
            source=source,
            status=JobStatus.FAILED,
            coverage=Coverage.PARTIAL,
            error_code=reason[:64],
            started_at=now,
            finished_at=now,
        )
    )
    session.commit()
    return job
