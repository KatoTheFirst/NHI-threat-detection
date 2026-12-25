"""Đối chiếu sự kiện với baseline đã duyệt và lưu tín hiệu hành vi."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis.baselines import FREQUENCY_RULE, NOVELTY_RULES, EventRow, iter_events
from app.analysis.behavior import PARAMS, WINDOW, check_frequency, find_novelty
from app.analysis.signal_store import SignalDraft, SignalStore, Subject, is_service_linked
from app.db.models import (
    BehavioralProfile,
    Confidence,
    Coverage,
    Dataset,
    NormalizedEvent,
    ProfileStatus,
    SignalCategory,
    SignalResult,
)
from app.schemas import sha256_json

INSUFFICIENT_BASELINE = "InsufficientBaseline"
CATEGORIES = {
    rule: SignalCategory.BEHAVIOR
    for rule in (*NOVELTY_RULES.values(), FREQUENCY_RULE, INSUFFICIENT_BASELINE)
}
MAX_LISTED = 20

DETAILS = {
    # Lý do
    "api_not_in_baseline": "API này chưa xuất hiện trong giai đoạn học.",
    "resource_not_in_baseline": "Nhóm tài nguyên này chưa xuất hiện trong giai đoạn học.",
    "source_not_in_baseline": "Nguồn mạng này chưa xuất hiện trong giai đoạn học.",
    "client_not_in_baseline": "Công cụ truy cập này chưa xuất hiện trong giai đoạn học.",
    "rate_above_history": "Số yêu cầu trong giờ cao hơn rõ so với cùng khung giờ trong lịch sử.",
    "no_approved_baseline": "Chưa có baseline đã duyệt cho identity và workload này.",
    "only_unapproved_baseline": "Chỉ có baseline chưa duyệt nên không dùng để so sánh.",
    "too_few_events": "Giai đoạn học có quá ít sự kiện cho ít nhất một đặc trưng.",
    "too_few_days": "Giai đoạn học có quá ít ngày hoạt động cho ít nhất một đặc trưng.",
    "too_many_values": "Đặc trưng có quá nhiều giá trị khác nhau nên tính mới không còn ý nghĩa.",
    "too_few_slot_samples": "Khung giờ này có quá ít mẫu để so tần suất.",
    # Giới hạn
    "new_is_not_attack": "Hành vi mới có thể là thay đổi hợp lệ, không chứng minh tấn công.",
    "coverage_not_confirmed": "Log của giai đoạn học chưa được xác nhận là đầy đủ.",
    "workload_unresolved": "Baseline có thể gộp nhiều workload vì chưa xác định được workload.",
    "baseline_old": "Baseline được học từ quá lâu trước sự kiện.",
    "late_training_events": "Có sự kiện của giai đoạn học đến sau khi baseline được duyệt.",
    "previously_denied": "API này từng bị từ chối trong giai đoạn học.",
    "source_or_client_can_change": "IP và user agent dễ thay đổi, không chứng minh nguồn gốc.",
    "zero_spread": "Lịch sử gần như không dao động nên dùng độ lệch tối thiểu.",
    "mixed_day_types": "Thiếu mẫu riêng cho ngày thường hoặc cuối tuần nên so với mọi ngày.",
}

_REASONS = {
    "apis": "api_not_in_baseline",
    "resources": "resource_not_in_baseline",
    "sources": "source_not_in_baseline",
    "clients": "client_not_in_baseline",
}


@dataclass
class _Segment:
    """Các baseline của một identity và một workload."""

    active: list[BehavioralProfile] = field(default_factory=list)  # theo effective_from
    has_draft: bool = False

    def effective(self, at: datetime) -> BehavioralProfile | None:
        position = bisect_right([b.effective_from for b in self.active], at)
        for baseline in reversed(self.active[:position]):
            if baseline.effective_to is None or at < baseline.effective_to:
                return baseline
        return None

    def is_history(self, at: datetime) -> bool:
        """Thuộc giai đoạn học hoặc trước đó, nên không cần baseline để so."""
        return any(at < baseline.window_end for baseline in self.active)


@dataclass
class _Window:
    baseline: BehavioralProfile
    identity_arn: str
    count: int = 0
    event_ids: list[str] = field(default_factory=list)


def baseline_ref(baseline: BehavioralProfile) -> dict[str, Any]:
    return {
        "id": str(baseline.id),
        "version": baseline.version,
        "segment": baseline.segment,
        "model_version": baseline.model_version,
        "window_start": baseline.window_start.isoformat(),
        "window_end": baseline.window_end.isoformat(),
        "events": baseline.sample_count,
    }


class BehaviorRunner:
    """Đánh giá lại toàn bộ dataset. Sự kiện đến muộn được xét theo thời điểm xảy ra."""

    def __init__(self, session: Session, dataset: Dataset, normalizer_version: str) -> None:
        self.session, self.dataset_id = session, dataset.id
        self.normalizer_version = normalizer_version
        self.store = SignalStore(session, dataset.id, CATEGORIES, DETAILS)
        self.summary = self.store.summary
        self.segments: dict[tuple[UUID, str], _Segment] = defaultdict(_Segment)
        self.late: dict[UUID, bool] = {}
        self.windows: dict[tuple[UUID, str, str, datetime], _Window] = {}
        # (identity, segment) -> đặc trưng hoặc "baseline" -> lý do
        self.missing: dict[tuple[UUID, str], dict[str, str]] = defaultdict(dict)
        self.arns: dict[UUID, str] = {}

    def run(self) -> dict[str, int]:
        self.store.lock()
        self._load_baselines()
        batches = iter_events(self.session, self.dataset_id, self.normalizer_version)
        for batch in batches:
            self.store.lock()
            self._run_batch(batch)
            self.session.commit()
        self.store.lock()
        self._run_frequency()
        self._run_insufficient()
        self.session.commit()
        return dict(self.summary)

    def _load_baselines(self) -> None:
        baselines = self.session.scalars(
            select(BehavioralProfile)
            .where(BehavioralProfile.dataset_id == self.dataset_id)
            .order_by(BehavioralProfile.effective_from)
        )
        for baseline in baselines:
            segment = self.segments[baseline.identity_id, baseline.segment]
            if baseline.status is ProfileStatus.DRAFT:
                segment.has_draft = True
            else:
                segment.active.append(baseline)

    def _run_batch(self, batch: list[EventRow]) -> None:
        rules = tuple(NOVELTY_RULES.values())
        current = self.store.current(rules, [f"event:{row.id}" for row in batch])
        for row in batch:
            if is_service_linked(row.identity_arn):
                continue
            self.arns[row.identity_id] = row.identity_arn
            baseline = self._baseline(row)
            drafts = self._novelty(row, baseline) if baseline else []
            subject = Subject(f"event:{row.id}", row.identity_id, row.id)
            self.store.save(
                subject,
                drafts,
                rules,
                current.get(subject.key, {}),
                behavioral_profile_id=baseline.id if baseline else None,
            )

    def _baseline(self, row: EventRow) -> BehavioralProfile | None:
        key = (row.identity_id, row.segment)
        segment = self.segments[key]
        at = row.observation.occurred_at
        baseline = segment.effective(at)
        if baseline is None:
            if segment.is_history(at):
                self.summary["events_in_history"] += 1
            else:
                self.summary["events_without_baseline"] += 1
                reason = "only_unapproved_baseline" if segment.has_draft else "no_approved_baseline"
                self.missing[key]["baseline"] = reason
            return None
        self.summary["events_compared"] += 1
        for name, state in baseline.features["sufficiency"].items():
            if state["reason"]:
                self.missing[key][name] = state["reason"]
        if api := row.observation.api:
            window = self.windows.setdefault(
                (*key, api, row.observation.window), _Window(baseline, row.identity_arn)
            )
            window.count += 1
            if len(window.event_ids) < MAX_LISTED:
                window.event_ids.append(str(row.event_id))
        return baseline

    def _limitations(self, baseline: BehavioralProfile, at: datetime) -> list[str]:
        found = ["new_is_not_attack"]
        if baseline.coverage is not Coverage.COMPLETE:
            found.append("coverage_not_confirmed")
        if baseline.workload_id is None:
            found.append("workload_unresolved")
        if at - baseline.window_end > timedelta(days=baseline.params["stale_after_days"]):
            found.append("baseline_old")
        if self._has_late_events(baseline):
            found.append("late_training_events")
        return found

    def _has_late_events(self, baseline: BehavioralProfile) -> bool:
        if baseline.id not in self.late:
            event = NormalizedEvent
            self.late[baseline.id] = bool(
                self.session.scalar(
                    select(func.count()).where(
                        event.identity_id == baseline.identity_id,
                        event.normalizer_version == self.normalizer_version,
                        event.workload_id.is_not_distinct_from(baseline.workload_id),
                        event.occurred_at >= baseline.window_start,
                        event.occurred_at < baseline.window_end,
                        event.received_at > baseline.approved_at,
                    )
                )
            )
        return self.late[baseline.id]

    def _novelty(self, row: EventRow, baseline: BehavioralProfile) -> list[SignalDraft]:
        item = row.observation
        drafts = []
        for novelty in find_novelty(item, baseline.features):
            known = baseline.features["values"][novelty.feature]
            limitations = self._limitations(baseline, item.occurred_at)
            confidence = Confidence.MEDIUM
            if novelty.feature in ("sources", "clients"):
                limitations.append("source_or_client_can_change")
                confidence = Confidence.LOW
            elif baseline.coverage is not Coverage.COMPLETE or novelty.seen_denied:
                confidence = Confidence.LOW
            if novelty.seen_denied:
                limitations.append("previously_denied")
            drafts.append(
                SignalDraft(
                    NOVELTY_RULES[novelty.feature],
                    SignalResult.MATCH,
                    [_REASONS[novelty.feature]],
                    confidence,
                    limitations,
                    {
                        "identity_arn": row.identity_arn,
                        "event_id": str(row.event_id),
                        "occurred_at": item.occurred_at.isoformat(),
                        "outcome": item.outcome.value,
                        "observed": {
                            "value": novelty.value,
                            "api": item.api,
                            "object_key": row.object_key,
                            "source_ip_address": row.source_ip,
                            "user_agent": row.user_agent,
                        },
                        "history": {
                            "distinct_values": len(known),
                            "most_common": [
                                {"value": value, "events": events}
                                for value, events in sorted(
                                    known.items(), key=lambda pair: (-pair[1], pair[0])
                                )[:MAX_LISTED]
                            ],
                        },
                        "baseline": baseline_ref(baseline),
                    },
                )
            )
        return drafts

    def _run_frequency(self) -> None:
        rules = (FREQUENCY_RULE,)
        current = self.store.current(rules)
        for (identity_id, segment, api, start), window in sorted(
            self.windows.items(), key=lambda pair: (pair[0][3], str(pair[0]))
        ):
            slots = window.baseline.features["frequency"].get(api)
            drafts = []
            if slots is not None:  # API chưa có lịch sử thuộc về NewAPI
                result = check_frequency(window.count, start, slots, window.baseline.params)
                if result.unusual is None:
                    self.missing[identity_id, segment]["frequency"] = "too_few_slot_samples"
                elif result.unusual:
                    limitations = self._limitations(window.baseline, start)
                    if result.floor_used:
                        limitations.append("zero_spread")
                    if result.fallback:
                        limitations.append("mixed_day_types")
                    weak = window.baseline.coverage is not Coverage.COMPLETE or result.fallback
                    evidence = {
                        "identity_arn": window.identity_arn,
                        "api": api,
                        "window_start": start.isoformat(),
                        "window_end": (start + WINDOW).isoformat(),
                        "observed": {
                            "requests": window.count,
                            "sample_event_ids": window.event_ids,
                        },
                        "history": {"slot": result.slot, **result.history},
                        "score": result.score,
                        "scale": result.scale,
                        "threshold": window.baseline.params["z_threshold"],
                        "hours_utc": window.baseline.features["hours_utc"],
                        "baseline": baseline_ref(window.baseline),
                    }
                    drafts.append(
                        SignalDraft(
                            FREQUENCY_RULE,
                            SignalResult.MATCH,
                            ["rate_above_history"],
                            Confidence.LOW if weak else Confidence.MEDIUM,
                            limitations,
                            evidence,
                        )
                    )
            name = sha256_json({"api": api})[:16]
            key = f"window:{identity_id}:{segment}:{name}:{start:%Y%m%dT%H}"
            self.store.save(
                Subject(key, identity_id),
                drafts,
                rules,
                current.pop(key, {}),
                behavioral_profile_id=window.baseline.id,
            )
        self._clear(current, rules)

    def _run_insufficient(self) -> None:
        rules = (INSUFFICIENT_BASELINE,)
        current = self.store.current(rules)
        for (identity_id, segment), missing in self.missing.items():
            if not missing:
                continue
            active = self.segments[identity_id, segment].active
            baseline = active[-1] if active else None
            evidence = {
                "identity_arn": self.arns[identity_id],
                "segment": segment,
                "missing": dict(sorted(missing.items())),
                "required": {
                    name: (baseline.params if baseline else PARAMS)[name]
                    for name in ("min_events", "min_active_days", "min_slot_samples")
                },
                "observed": baseline.features["sufficiency"] if baseline else None,
                "baseline": baseline_ref(baseline) if baseline else None,
            }
            key = f"baseline:{identity_id}:{segment}"
            self.store.save(
                Subject(key, identity_id),
                [
                    SignalDraft(
                        INSUFFICIENT_BASELINE,
                        SignalResult.INSUFFICIENT_EVIDENCE,
                        sorted(set(missing.values())),
                        evidence=evidence,
                    )
                ],
                rules,
                current.pop(key, {}),
                behavioral_profile_id=baseline.id if baseline else None,
            )
        self._clear(current, rules)

    def _clear(self, leftovers: dict[str, dict], rules: tuple[str, ...]) -> None:
        """Kết quả cũ của đối tượng không còn được đánh giá, ví dụ do đổi baseline."""
        for key, by_rule in leftovers.items():
            identity_id = next(iter(by_rule.values())).identity_id
            self.store.save(Subject(key, identity_id), [], rules, by_rule)
