"""Chụp IAM và EC2 vào database trong một CollectionJob.

Mỗi lần chụp thêm bản ghi mới, không sửa bản cũ. Hai lần chụp liên tiếp giống nhau không chứng
minh cấu hình không đổi ở giữa.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.aws.access import AwsError
from app.aws.ec2 import InstanceRecord, collect_instances
from app.aws.iam import (
    IamSnapshot,
    InstanceProfileRecord,
    RoleRecord,
    collect_iam,
    fetch_instance_profile,
)
from app.cloudtrail.redaction import redact
from app.db.models import (
    CollectionJob,
    Coverage,
    Dataset,
    IamPolicySnapshot,
    Identity,
    InstanceProfileSnapshot,
    JobStatus,
    WorkloadSnapshot,
)
from app.repository import DatasetRepository
from app.schemas import IdentityInput, sha256_json

logger = logging.getLogger(__name__)
SOURCE = "aws_inventory"

ClientFactory = Callable[..., Any]  # (service, region=None) -> client


def collect_inventory(
    session: Session,
    dataset: Dataset,
    client: ClientFactory,
    partition: str,
    regions: list[str],
    source: str = SOURCE,
) -> CollectionJob:
    """Tự commit. Một Region lỗi không chặn Region khác nhưng độ phủ thành partial."""
    repository = DatasetRepository(session, dataset.id)
    job = repository.add(
        CollectionJob(source=source, status=JobStatus.RUNNING, started_at=datetime.now(UTC))
    )
    session.commit()
    try:
        _collect(repository, job, client, partition, regions)
    except AwsError as error:  # không đọc được IAM thì không có gì để ghép
        session.rollback()
        job.status, job.coverage = JobStatus.FAILED, Coverage.PARTIAL
        job.error_code = error.reason[:64]
        logger.error("inventory failed", extra={"job_id": job.id, "error": error.message})
    except Exception:
        session.rollback()
        job.status, job.error_code = JobStatus.FAILED, "internal_error"
        job.finished_at = datetime.now(UTC)
        session.commit()
        raise
    job.finished_at = datetime.now(UTC)
    session.commit()
    logger.info("inventory finished", extra={"job_id": job.id, "status": job.status})
    return job


def _collect(
    repository: DatasetRepository,
    job: CollectionJob,
    client: ClientFactory,
    partition: str,
    regions: list[str],
) -> None:
    iam_client = client("iam")
    iam = collect_iam(iam_client)
    missing_documents = _store_roles(repository, job, iam)
    profiles = {profile.arn: profile for profile in iam.instance_profiles}

    region_status, instance_count, links = {}, 0, {}
    for region in regions:
        try:
            instances = collect_instances(client("ec2", region), region, partition)
        except AwsError as error:
            region_status[region] = error.reason
            logger.warning("region failed", extra={"job_id": job.id, "error": error.message})
            continue
        region_status[region] = "ok"
        instance_count += len(instances)
        for instance in instances:
            link = _store_instance(repository, job, instance, profiles, iam_client)
            links[link] = links.get(link, 0) + 1

    for profile in profiles.values():
        if profile is not None:
            _store_profile(repository, job, iam.observed_at, profile)

    complete = (
        missing_documents == 0
        and all(status == "ok" for status in region_status.values())
        and "profile_not_readable" not in links
    )
    job.coverage = Coverage.COMPLETE if complete else Coverage.PARTIAL
    job.status = JobStatus.SUCCEEDED if complete else JobStatus.PARTIAL
    job.details = {
        "roles": len(iam.roles),
        "instance_profiles": sum(profile is not None for profile in profiles.values()),
        "policy_documents_missing": missing_documents,
        "regions": region_status,
        "instances": instance_count,
        "instance_role_links": links,
    }


def _identity(repository: DatasetRepository, role: RoleRecord) -> Identity:
    data = IdentityInput(account_id=role.account_id, arn=role.arn, aws_unique_id=role.unique_id)
    return repository.get_or_create_identity(**data.model_dump(), name=role.name)


def _store_roles(repository: DatasetRepository, job: CollectionJob, iam: IamSnapshot) -> int:
    missing = 0
    for role in iam.roles:
        identity = _identity(repository, role)
        for policy in role.policies:
            missing += policy.document is None
            repository.session.add(
                IamPolicySnapshot(
                    dataset_id=repository.dataset_id,
                    identity_id=identity.id,
                    collection_job_id=job.id,
                    policy_type=policy.policy_type,
                    policy_name=policy.name,
                    policy_arn=policy.arn,
                    policy_version=policy.version,
                    document=policy.document,
                    document_sha256=(
                        None if policy.document is None else sha256_json(policy.document)
                    ),
                    observed_at=iam.observed_at,
                )
            )
    repository.session.flush()
    return missing


def _store_profile(
    repository: DatasetRepository,
    job: CollectionJob,
    observed_at: datetime,
    profile: InstanceProfileRecord,
) -> None:
    repository.add(
        InstanceProfileSnapshot(
            collection_job_id=job.id,
            observed_at=observed_at,
            arn=profile.arn,
            aws_unique_id=profile.unique_id,
            name=profile.name,
            identity_id=_identity(repository, profile.role).id if profile.role else None,
        )
    )


def _resolve_role(
    instance: InstanceRecord, profiles: dict[str, InstanceProfileRecord | None], iam_client
) -> tuple[RoleRecord | None, str]:
    """Trả role và lý do. ID của profile phải khớp vì ARN được dùng lại khi tạo lại profile."""
    arn = instance.profile_arn
    if arn is None:
        return None, "no_instance_profile"
    if arn not in profiles:
        try:
            profiles[arn] = fetch_instance_profile(iam_client, arn.rsplit("/", 1)[-1])
        except AwsError:
            profiles[arn] = None
    profile = profiles[arn]
    if profile is None:
        return None, "profile_not_readable"
    if profile.arn != arn or profile.unique_id != instance.profile_unique_id:
        return None, "profile_id_mismatch"
    if profile.role is None:
        return None, "profile_without_role"
    return profile.role, "observed"


def _store_instance(
    repository: DatasetRepository,
    job: CollectionJob,
    instance: InstanceRecord,
    profiles: dict[str, InstanceProfileRecord | None],
    iam_client,
) -> str:
    role, link = _resolve_role(instance, profiles, iam_client)
    workload = repository.get_or_create_workload(instance.account_id, instance.arn)
    repository.add(
        WorkloadSnapshot(
            collection_job_id=job.id,
            workload_id=workload.id,
            observed_at=instance.observed_at,
            region=instance.region,
            state=instance.state,
            vpc_id=instance.vpc_id,
            subnet_id=instance.subnet_id,
            ip_addresses=instance.ip_addresses,
            tags=redact(instance.tags),
            instance_profile_arn=instance.profile_arn,
            instance_profile_unique_id=instance.profile_unique_id,
            identity_id=_identity(repository, role).id if role else None,
            role_link=link,
        )
    )
    return link
