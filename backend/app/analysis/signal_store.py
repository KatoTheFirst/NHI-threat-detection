"""Lưu tín hiệu theo đối tượng được đánh giá. Kết quả đổi thì thêm revision, không sửa bản cũ."""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.db.models import (
    Confidence,
    Dataset,
    DetectionSignal,
    SignalCategory,
    SignalResult,
)
from app.repository import DatasetRepository
from app.schemas import sha256_json

RULE_VERSION = "1"
LINKED_ROLE_PATH = ":role/aws-service-role/"


@dataclass
class SignalDraft:
    rule: str
    result: SignalResult
    reasons: list[str]
    confidence: Confidence | None = None
    limitations: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Subject:
    """Đối tượng của tín hiệu: một sự kiện, một identity hoặc một khung giờ."""

    key: str
    identity_id: UUID | None
    event_id: UUID | None = None


def is_service_linked(arn: str | None) -> bool:
    """Role do dịch vụ AWS sở hữu, không phải NHI của người dùng."""
    return LINKED_ROLE_PATH in (arn or "")


class SignalStore:
    def __init__(
        self,
        session: Session,
        dataset_id: UUID,
        categories: Mapping[str, SignalCategory],
        details: Mapping[str, str],
    ) -> None:
        self.session = session
        self.repository = DatasetRepository(session, dataset_id)
        self.categories, self.details = categories, details
        self.summary: Counter[str] = Counter()

    def lock(self) -> None:
        """Hai lần phân tích song song trên cùng dataset phải chờ nhau. Giữ tới khi commit."""
        key = str(self.repository.dataset_id)
        self.session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))

    def current(
        self, rules: Collection[str], keys: Collection[str] | None = None
    ) -> dict[str, dict[str, DetectionSignal]]:
        """Bản mới nhất theo đối tượng rồi theo quy tắc. keys là None thì lấy mọi đối tượng."""
        signal = DetectionSignal
        query = select(signal).where(
            signal.dataset_id == self.repository.dataset_id,
            signal.rule_version == RULE_VERSION,
            signal.rule_id.in_(rules),
        )
        if keys is not None:
            query = query.where(signal.subject_key.in_(keys))
        query = query.ext(distinct_on(signal.subject_key, signal.rule_id)).order_by(
            signal.subject_key, signal.rule_id, signal.input_revision.desc()
        )
        result: dict[str, dict[str, DetectionSignal]] = {}
        for row in self.session.scalars(query):
            result.setdefault(row.subject_key, {})[row.rule_id] = row
        return result

    def save(
        self,
        subject: Subject,
        drafts: Collection[SignalDraft],
        rules: Collection[str],
        current: Mapping[str, DetectionSignal],
        basis: dict[str, Any] | None = None,
        **links: UUID | None,
    ) -> None:
        """rules: mọi quy tắc vừa được xét. Quy tắc không có draft nghĩa là không khớp."""
        by_rule = {draft.rule: draft for draft in drafts}
        for rule in rules:
            previous, draft = current.get(rule), by_rule.get(rule)
            if draft is None:
                # Chỉ ghi no_match khi cần thay một kết quả cũ không còn đúng.
                if previous is None or previous.result is SignalResult.NO_MATCH:
                    continue
                draft = SignalDraft(rule, SignalResult.NO_MATCH, [])
            values = {
                "result": draft.result.value,
                "confidence": draft.confidence.value if draft.confidence else None,
                "reasons": self._explain(draft.reasons),
                "evidence": draft.evidence,
                "limitations": self._explain(draft.limitations),
            }
            digest = sha256_json({**values, "profile": basis})
            if draft.result is not SignalResult.NO_MATCH:
                self.summary[f"{rule}:{draft.result.value}"] += 1
            if previous is not None and previous.content_digest == digest:
                continue
            self.summary["records_written"] += 1
            # Không flush từng dòng: SQLAlchemy ghi theo lô khi commit hoặc truy vấn kế tiếp.
            self.session.add(
                DetectionSignal(
                    dataset_id=self.repository.dataset_id,
                    subject_key=subject.key,
                    normalized_event_id=subject.event_id,
                    identity_id=subject.identity_id,
                    category=self.categories[rule],
                    rule_id=rule,
                    rule_version=RULE_VERSION,
                    input_revision=previous.input_revision + 1 if previous else 1,
                    content_digest=digest,
                    **values,
                    **links,
                )
            )

    def _explain(self, codes: list[str]) -> list[dict[str, str]]:
        return [{"code": code, "detail": self.details[code]} for code in codes]


def current_signal_ids(dataset_id: UUID) -> Select:
    """ID bản mới nhất của từng quy tắc trên từng đối tượng."""
    signal = DetectionSignal
    return (
        select(signal.id)
        .where(signal.dataset_id == dataset_id, signal.rule_version == RULE_VERSION)
        .ext(distinct_on(signal.subject_key, signal.rule_id))
        .order_by(signal.subject_key, signal.rule_id, signal.input_revision.desc())
    )


def list_signals(
    session: Session, dataset: Dataset, rule: str | None = None, limit: int = 100
) -> list[DetectionSignal]:
    """Kết quả hiện hành, mới nhất trước. Bản đã bị thay thế và no_match không được trả."""
    signal = DetectionSignal
    query = select(signal).where(
        signal.id.in_(current_signal_ids(dataset.id)), signal.result != SignalResult.NO_MATCH
    )
    if rule:
        query = query.where(signal.rule_id == rule)
    return list(session.scalars(query.order_by(signal.created_at.desc(), signal.id).limit(limit)))
