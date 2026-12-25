"""API baseline hành vi. Mọi đường dẫn đều cần quyền quản trị."""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.analysis import baselines
from app.analysis.service import analyze_dataset
from app.api.auth import Admin, require_admin
from app.api.profiles import Db, OutputModel, find_identity
from app.cloudtrail.normalizer import NORMALIZER_VERSION
from app.core.errors import NotFoundError
from app.db.models import BehavioralProfile, Coverage, Dataset, ProfileStatus
from app.repository import DatasetRepository
from app.schemas import InputModel, UtcDatetime

router = APIRouter(tags=["baselines"], dependencies=[Depends(require_admin)])


class BaselineSummary(OutputModel):
    id: uuid.UUID
    identity_id: uuid.UUID
    segment: str
    workload_id: uuid.UUID | None
    version: int
    status: ProfileStatus
    model_version: str
    window_start: datetime
    window_end: datetime
    sample_count: int
    coverage: Coverage
    excluded: dict[str, int]
    effective_from: datetime | None
    effective_to: datetime | None
    approver_ref: str | None
    approved_at: datetime | None


class BaselineOut(BaselineSummary):
    params: dict[str, Any]
    learning_input: dict[str, Any]
    features: dict[str, Any]


class ApproveBaseline(InputModel):
    effective_from: UtcDatetime | None = None
    replace_current: bool = False


def _baseline(session: Db, baseline_id: uuid.UUID) -> BehavioralProfile:
    baseline = session.get(BehavioralProfile, baseline_id)
    if baseline is None:
        raise NotFoundError("Baseline not found")
    return baseline


def _analyze(session: Db, dataset_id: uuid.UUID) -> None:
    """Gắn tín hiệu cho mọi sự kiện trước, để sự kiện bị cảnh báo không lọt vào dữ liệu học."""
    analyze_dataset(session, session.get(Dataset, dataset_id), NORMALIZER_VERSION)


@router.get("/identities/{identity_id}/baselines")
def list_baselines(session: Db, identity_id: uuid.UUID) -> list[BaselineSummary]:
    find_identity(session, identity_id)
    baseline = BehavioralProfile
    return list(
        session.scalars(
            select(baseline)
            .where(baseline.identity_id == identity_id)
            .order_by(baseline.segment, baseline.version.desc())
        )
    )


@router.post("/identities/{identity_id}/baselines", status_code=201)
def build_baselines(
    session: Db, identity_id: uuid.UUID, body: baselines.LearningInput
) -> list[BaselineOut]:
    """Dựng bản nháp, mỗi workload một bản. Chưa có hiệu lực cho tới khi được duyệt."""
    identity, repository = find_identity(session, identity_id)
    _analyze(session, identity.dataset_id)
    created = baselines.build(repository, identity, body, NORMALIZER_VERSION)
    session.commit()
    return created


@router.get("/baselines/{baseline_id}")
def get_baseline(session: Db, baseline_id: uuid.UUID) -> BaselineOut:
    return _baseline(session, baseline_id)


@router.post("/baselines/{baseline_id}/approve")
def approve_baseline(
    session: Db, baseline_id: uuid.UUID, body: ApproveBaseline, admin: Admin
) -> BaselineSummary:
    baseline = _baseline(session, baseline_id)
    _analyze(session, baseline.dataset_id)
    baselines.approve(
        DatasetRepository(session, baseline.dataset_id),
        baseline,
        admin,
        NORMALIZER_VERSION,
        body.effective_from,
        body.replace_current,
    )
    session.commit()
    return baseline


@router.post("/baselines/{baseline_id}/retire")
def retire_baseline(session: Db, baseline_id: uuid.UUID) -> BaselineSummary:
    baseline = baselines.retire(session, _baseline(session, baseline_id))
    session.commit()
    return baseline
