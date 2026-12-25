"""Điểm vào chung của các bước phân tích."""

from collections import Counter

from sqlalchemy.orm import Session

from app.analysis.behavior_runner import CATEGORIES as BEHAVIOR_CATEGORIES
from app.analysis.behavior_runner import DETAILS as BEHAVIOR_DETAILS
from app.analysis.behavior_runner import BehaviorRunner
from app.analysis.signals import CATEGORIES as CONTEXT_CATEGORIES
from app.analysis.signals import DETAILS as CONTEXT_DETAILS
from app.analysis.signals import SignalRunner
from app.db.models import Dataset

ALL_DETAILS = {**CONTEXT_DETAILS, **BEHAVIOR_DETAILS}
ALL_CATEGORIES = {**CONTEXT_CATEGORIES, **BEHAVIOR_CATEGORIES}


def analyze_dataset(session: Session, dataset: Dataset, normalizer_version: str) -> dict[str, int]:
    """Tín hiệu ngữ cảnh trước, tín hiệu hành vi sau. Tự commit theo lô."""
    summary = Counter(SignalRunner(session, dataset, normalizer_version).run())
    summary.update(BehaviorRunner(session, dataset, normalizer_version).run())
    return dict(sorted(summary.items()))
