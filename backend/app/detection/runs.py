"""Chạy phát hiện khi, và chỉ khi, đầu vào của dataset đã đổi."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.behavior import MODEL_VERSION
from app.analysis.signal_store import RULE_VERSION
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.db.models import (
    BehavioralProfile,
    BusinessProfile,
    Dataset,
    DetectionRun,
    IamPolicySnapshot,
    JobStatus,
    RawEvent,
    WorkloadSnapshot,
)
from app.detection.engine import ENGINE_VERSION, DetectionEngine
from app.schemas import sha256_json


def fingerprint(session: Session, dataset_id: UUID) -> str:
    """Tóm tắt mọi đầu vào. Ngày UTC có mặt vì hồ sơ có thể bắt đầu hoặc hết hiệu lực."""

    def count(model) -> int:
        return session.scalar(
            select(func.count()).select_from(model).where(model.dataset_id == dataset_id)
        )

    profiles = session.execute(
        select(
            BusinessProfile.id,
            BusinessProfile.revision,
            BusinessProfile.status,
            BusinessProfile.valid_to,
        )
        .where(BusinessProfile.dataset_id == dataset_id)
        .order_by(BusinessProfile.id)
    )
    baselines = session.execute(
        select(BehavioralProfile.id, BehavioralProfile.status, BehavioralProfile.effective_to)
        .where(BehavioralProfile.dataset_id == dataset_id)
        .order_by(BehavioralProfile.id)
    )
    return sha256_json(
        {
            "counts": [count(m) for m in (RawEvent, IamPolicySnapshot, WorkloadSnapshot)],
            "profiles": [[str(value) for value in row] for row in profiles],
            "baselines": [[str(value) for value in row] for row in baselines],
            "versions": [NORMALIZER_VERSION, RULE_VERSION, MODEL_VERSION, ENGINE_VERSION],
            "day": datetime.now(UTC).date().isoformat(),
        }
    )


def last_run(session: Session, dataset_id: UUID) -> DetectionRun | None:
    return session.scalar(
        select(DetectionRun)
        .where(DetectionRun.dataset_id == dataset_id)
        .order_by(DetectionRun.started_at.desc())
        .limit(1)
    )


def is_pending(session: Session, dataset_id: UUID) -> bool:
    done = session.scalar(
        select(DetectionRun.fingerprint)
        .where(DetectionRun.dataset_id == dataset_id, DetectionRun.status == JobStatus.SUCCEEDED)
        .order_by(DetectionRun.started_at.desc())
        .limit(1)
    )
    return done != fingerprint(session, dataset_id)


def run_detection(session: Session, dataset: Dataset, trigger: str) -> dict[str, int]:
    """Tính fingerprint trước khi chạy: dữ liệu đến trong lúc chạy sẽ kích hoạt lần sau."""
    run = DetectionRun(
        dataset_id=dataset.id,
        trigger=trigger,
        status=JobStatus.RUNNING,
        fingerprint=fingerprint(session, dataset.id),
        started_at=datetime.now(UTC),
        summary={},
    )
    session.add(run)
    session.commit()
    run_id = run.id
    try:
        summary = DetectionEngine(session, dataset).run()
    except Exception as error:
        session.rollback()
        _finish(session, run_id, JobStatus.FAILED, {}, type(error).__name__[:64])
        raise
    _finish(session, run_id, JobStatus.SUCCEEDED, summary, None)
    return summary


def _finish(
    session: Session, run_id: UUID, status: JobStatus, summary: dict, error_code: str | None
) -> None:
    run = session.get_one(DetectionRun, run_id)
    run.status, run.summary, run.error_code = status, summary, error_code
    run.finished_at = datetime.now(UTC)
    session.commit()
