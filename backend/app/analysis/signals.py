"""Sinh tín hiệu có cấu trúc từ cấu hình và sự kiện. Đây không phải cảnh báo hay kết luận tấn công.

Hàm evaluate_* là hàm thuần. SignalRunner đọc dữ liệu, gọi chúng và lưu kết quả.
"""

from bisect import bisect_right
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session, selectinload

from app.analysis.context import (
    ContextResult,
    DeclaredContext,
    EventContext,
    Match,
    WorkloadObservation,
    analyze_context,
    parse_ip,
)
from app.analysis.permissions import PolicySet, load_policies
from app.analysis.policy import (
    MISSING,
    SUPPORTED_ACTIONS,
    UNEVALUATED_LAYERS,
    declared_grants,
    evaluate,
)
from app.analysis.profiles import is_effective, profile_scopes
from app.analysis.scope import excess_grants
from app.analysis.signal_store import SignalDraft, SignalStore, Subject, is_service_linked
from app.db.models import (
    ActionStatus,
    BusinessProfile,
    Confidence,
    Dataset,
    DetectionSignal,
    EventOutcome,
    IamPolicySnapshot,
    Identity,
    NormalizedEvent,
    ProfileStatus,
    RawEvent,
    SignalCategory,
    SignalResult,
    StsSession,
    Workload,
    WorkloadSnapshot,
)
from app.repository import DatasetRepository

BATCH_SIZE = 500
MAX_EXCESS_ITEMS = 100

EXCESSIVE_PERMISSION = "ExcessiveDeclaredPermission"
ACTION_OUTSIDE = "ActionOutsideBusinessScope"
RESOURCE_OUTSIDE = "ResourceOutsideBusinessScope"
UNEXPECTED_NETWORK = "UnexpectedNetworkContext"
UNMAPPED_WORKLOAD = "UnmappedWorkload"
INSUFFICIENT_CONTEXT = "InsufficientContext"

CATEGORIES = {
    EXCESSIVE_PERMISSION: SignalCategory.CONFIGURATION,
    ACTION_OUTSIDE: SignalCategory.ACTIVITY,
    RESOURCE_OUTSIDE: SignalCategory.ACTIVITY,
    UNEXPECTED_NETWORK: SignalCategory.CONTEXT,
    UNMAPPED_WORKLOAD: SignalCategory.CONTEXT,
    INSUFFICIENT_CONTEXT: SignalCategory.CONTEXT,
}

EVENT_RULES = tuple(rule for rule in CATEGORIES if rule != EXCESSIVE_PERMISSION)

DETAILS = {
    # Lý do
    "declared_beyond_profile": "Policy khai báo quyền rộng hơn phạm vi nghiệp vụ đã duyệt.",
    "action_not_in_profile": "Hồ sơ đã duyệt không có action này.",
    "outside_approved_hours": "Action có trong hồ sơ nhưng ngoài khung giờ UTC được duyệt.",
    "resource_not_in_profile": "Action có trong hồ sơ nhưng tài nguyên nằm ngoài phạm vi.",
    "scope_for_other_workload": "Phạm vi này chỉ được duyệt cho workload khác.",
    "request_succeeded": "CloudTrail ghi nhận yêu cầu thành công.",
    "request_denied": "AWS đã từ chối yêu cầu, thao tác không xảy ra.",
    "request_failed": "Yêu cầu trả về lỗi khác từ chối truy cập.",
    "request_outcome_unknown": "Không xác định được kết quả của yêu cầu.",
    "source_ip_not_in_profile": "IP nguồn không thuộc dải mạng đã duyệt.",
    "vpc_endpoint_not_in_profile": "VPC endpoint không thuộc danh sách đã duyệt.",
    "workload_not_in_profile": "Credential được cấp cho instance không có trong hồ sơ.",
    "session_name_only": "Chỉ có tên phiên giống instance ID, chưa đủ để gán workload.",
    "no_workload_evidence": "Không có căn cứ để gán sự kiện cho một workload.",
    "no_approved_profile": "Không có hồ sơ đã duyệt có hiệu lực.",
    "only_unapproved_profile": "Chỉ có hồ sơ chưa duyệt nên không dùng để đối chiếu.",
    "unsupported_api": "API nằm ngoài phạm vi ánh xạ được hỗ trợ.",
    "resource_unknown": "Không xác định được tài nguyên của yêu cầu.",
    "scope_workload_unresolved": "Phạm vi chỉ áp dụng cho workload cụ thể nhưng chưa rõ workload.",
    "identity_unknown": "Không xác định được role thực hiện yêu cầu.",
    "no_expected_workloads": "Hồ sơ không khai báo workload.",
    "no_approved_network": "Hồ sơ không khai báo mạng hoặc endpoint.",
    "request_made_through_aws_service": "Yêu cầu đi qua dịch vụ AWS nên không rõ mạng nguồn.",
    "source_ip_not_usable": "Sự kiện không có IP nguồn dùng được.",
    "vpc_endpoint_not_recorded": "IP nội bộ nhưng sự kiện không ghi VPC endpoint.",
    "document_not_readable": "Có policy gắn với role nhưng không đọc được nội dung.",
    "malformed_statement": "Có câu lệnh policy không đúng cấu trúc.",
    "unsupported_element": "Có thành phần policy chưa được hỗ trợ.",
    # Giới hạn
    "effective_permission_unknown": "Không xét SCP, RCP, resource-based policy và session policy.",
    "not_proof_of_abuse": "Hồ sơ có thể thiếu nghiệp vụ mới. Tín hiệu không chứng minh lạm dụng.",
    "not_activity": "Đây là cấu hình, không cho biết quyền đã được sử dụng.",
    "network_not_proof_of_origin": "IP có thể đổi do NAT, proxy hoặc hạ tầng AWS.",
    "credentials_may_move": "Nơi cấp credential không chứng minh nơi gửi yêu cầu.",
    "profile_approved_after_event": "Hồ sơ được duyệt sau khi sự kiện xảy ra.",
    "policy_snapshot_after_event": "Policy được chụp sau sự kiện nên có thể đã khác.",
    "uncertain_grants": "Một số vùng quyền phụ thuộc điều kiện hoặc câu lệnh chưa đánh giá được.",
    "policies_incomplete": "Không phân tích được hết policy của role.",
}

OUTCOME_REASONS = {
    EventOutcome.SUCCEEDED: "request_succeeded",
    EventOutcome.DENIED: "request_denied",
    EventOutcome.FAILED: "request_failed",
    EventOutcome.UNKNOWN: "request_outcome_unknown",
}


@dataclass(frozen=True)
class ProfileView:
    """Hồ sơ đã duyệt có hiệu lực, hoặc lý do không có."""

    profile: BusinessProfile | None
    missing_reason: str = "no_approved_profile"

    @property
    def declared_context(self) -> DeclaredContext | None:
        if self.profile is None:
            return None
        return DeclaredContext(
            tuple(self.profile.expected_workloads),
            tuple(self.profile.approved_cidrs),
            tuple(self.profile.approved_vpc_endpoints),
            tuple(self.profile.expected_user_agents),
        )

    @property
    def ref(self) -> dict[str, Any] | None:
        if self.profile is None:
            return None
        return {
            "id": str(self.profile.id),
            "version": self.profile.version,
            "approved_at": self.profile.approved_at.isoformat(),
        }


# Cấu hình


def evaluate_configuration(
    policy_set: PolicySet, view: ProfileView, partition: str
) -> list[SignalDraft]:
    grants, problems = declared_grants(policy_set.policies)
    if not grants and not problems:
        return []  # không khai báo quyền S3 nào trong phạm vi hỗ trợ
    evidence = {"policies": policy_set.refs, "profile": view.ref}
    if view.profile is None:
        return [
            SignalDraft(
                INSUFFICIENT_CONTEXT,
                SignalResult.INSUFFICIENT_EVIDENCE,
                [view.missing_reason, *sorted(problems)],
                evidence={**evidence, "missing": {"business_scope": view.missing_reason}},
            )
        ]
    drafts = []
    excess = excess_grants(grants, profile_scopes(view.profile), partition)
    if excess:
        certain = any(grant.certain for grant in excess)
        limitations = ["effective_permission_unknown", "not_activity"]
        if not all(grant.certain for grant in excess):
            limitations.append("uncertain_grants")
        if problems:
            limitations.append("policies_incomplete")
        items = [
            {
                "action": grant.action,
                "resource": grant.resource,
                "certain": grant.certain,
                "notes": sorted(grant.notes),
                "sources": list(grant.sources),
            }
            for grant in sorted(excess, key=lambda g: (not g.certain, g.action, g.resource))
        ]
        drafts.append(
            SignalDraft(
                EXCESSIVE_PERMISSION,
                SignalResult.MATCH,
                ["declared_beyond_profile"],
                # Câu lệnh chưa đọc được có thể chứa Deny, nên không thể chắc chắn cao.
                Confidence.HIGH if certain and not problems else Confidence.MEDIUM,
                limitations,
                {**evidence, "excess": items[:MAX_EXCESS_ITEMS], "excess_count": len(items)},
            )
        )
    if problems:
        drafts.append(
            SignalDraft(
                INSUFFICIENT_CONTEXT,
                SignalResult.INSUFFICIENT_EVIDENCE,
                sorted(problems),
                evidence={**evidence, "missing": {"declared_permission": sorted(problems)}},
            )
        )
    return drafts


# Sự kiện


def evaluate_event(
    event: NormalizedEvent,
    view: ProfileView,
    context: ContextResult,
    policy_set: PolicySet,
    identity_arn: str | None,
) -> list[SignalDraft]:
    drafts: list[SignalDraft] = []
    missing: dict[str, str] = {}
    if event.identity_id is None:
        missing["identity"] = "identity_unknown"
    if event.action_status is ActionStatus.UNSUPPORTED:
        missing["action"] = "unsupported_api"
    if view.profile is None:
        missing["business_scope"] = view.missing_reason
    elif event.action_status is ActionStatus.MAPPED:
        drafts += _scope_signals(event, view.profile, context, missing)

    if view.profile is not None:
        if context.network_match is Match.UNEXPECTED:
            by_endpoint = context.network_reason == "vpc_endpoint_not_in_profile"
            drafts.append(
                SignalDraft(
                    UNEXPECTED_NETWORK,
                    SignalResult.MATCH,
                    [context.network_reason],
                    Confidence.MEDIUM if by_endpoint else Confidence.LOW,
                    ["network_not_proof_of_origin"],
                )
            )
        elif context.network_match is not Match.EXPECTED:
            missing["network"] = context.network_reason

    if context.workload_match is Match.UNKNOWN:
        drafts.append(
            SignalDraft(UNMAPPED_WORKLOAD, SignalResult.UNKNOWN, [context.workload_reason])
        )
    elif context.workload_match is Match.UNEXPECTED:
        drafts.append(
            SignalDraft(
                UNMAPPED_WORKLOAD,
                SignalResult.MATCH,
                [context.workload_reason],
                Confidence.MEDIUM,
                ["credentials_may_move"],
            )
        )
    elif context.workload_match is Match.NOT_DECLARED and view.profile is not None:
        missing["workload"] = context.workload_reason

    if missing:
        drafts.append(
            SignalDraft(
                INSUFFICIENT_CONTEXT,
                SignalResult.INSUFFICIENT_EVIDENCE,
                sorted(set(missing.values())),
                evidence={"missing": missing},
            )
        )
    _add_event_evidence(drafts, event, view, context, policy_set, identity_arn)
    return drafts


def _scope_signals(
    event: NormalizedEvent,
    profile: BusinessProfile,
    context: ContextResult,
    missing: dict[str, str],
) -> list[SignalDraft]:
    scopes = profile_scopes(profile)
    found: dict[str, tuple[str, list[dict]]] = {}
    for item in event.iam_actions:
        action, resource = item["action"], item["resource_arn"]
        if action not in SUPPORTED_ACTIONS:
            missing["action"] = "unsupported_api"
            continue
        same_action = [scope for scope in scopes if scope.action == action]
        if not same_action:
            found.setdefault(ACTION_OUTSIDE, ("action_not_in_profile", []))[1].append(item)
            continue
        if resource is None:
            missing["resource"] = "resource_unknown"
            continue
        in_place = [scope for scope in same_action if scope.contains(resource)]
        if not in_place:
            found.setdefault(RESOURCE_OUTSIDE, ("resource_not_in_profile", []))[1].append(item)
            continue
        # Giờ và workload phải đúng trên cùng một dòng phạm vi.
        on_time = [scope for scope in in_place if scope.contains_hour(event.occurred_at)]
        if not on_time:
            found.setdefault(ACTION_OUTSIDE, ("outside_approved_hours", []))[1].append(item)
        elif all(scope.workload_arn for scope in on_time):
            if context.workload_arn is None:
                missing["scope_workload"] = "scope_workload_unresolved"
            elif context.workload_arn not in {scope.workload_arn for scope in on_time}:
                found.setdefault(RESOURCE_OUTSIDE, ("scope_for_other_workload", []))[1].append(item)

    retroactive = profile.approved_at > event.occurred_at
    limitations = ["not_proof_of_abuse"]
    if retroactive:
        limitations.append("profile_approved_after_event")
    return [
        SignalDraft(
            rule,
            SignalResult.MATCH,
            [reason, OUTCOME_REASONS[event.outcome]],
            Confidence.MEDIUM if retroactive else Confidence.HIGH,
            list(limitations),
            {"outside_scope": items},
        )
        for rule, (reason, items) in found.items()
    ]


def request_context(event: NormalizedEvent, identity_arn: str | None) -> dict[str, Any]:
    """Khóa điều kiện suy được từ sự kiện. Khóa không có ở đây được coi là chưa biết."""
    context: dict[str, Any] = {}
    if identity_arn:
        context["aws:principalarn"] = identity_arn
    if (event.vpc_endpoint_id or "").startswith("vpce-"):
        context["aws:sourcevpce"] = event.vpc_endpoint_id
        context["aws:sourceip"] = MISSING  # AWS không gửi khóa này khi đi qua VPC endpoint
    elif parse_ip(event.source_ip_address):
        context["aws:sourceip"] = event.source_ip_address
    return context


def _add_event_evidence(
    drafts: list[SignalDraft],
    event: NormalizedEvent,
    view: ProfileView,
    context: ContextResult,
    policy_set: PolicySet,
    identity_arn: str | None,
) -> None:
    declared = []
    if policy_set.observed_at is not None:
        keys = request_context(event, identity_arn)
        for item in event.iam_actions:
            if item["resource_arn"] is None:
                continue
            decision = evaluate(policy_set.policies, item["action"], item["resource_arn"], keys)
            declared.append(
                {**item, "decision": decision.decision.value, "reasons": list(decision.reasons)}
            )
    common = {
        "identity_arn": identity_arn,
        "occurred_at": event.occurred_at.isoformat(),
        "event_name": event.event_name,
        "outcome": event.outcome.value,
        "error_code": event.error_code,
        "iam_actions": event.iam_actions,
        "profile": view.ref,
        "context": {**context.evidence, "user_agent_match": context.user_agent_match.value},
        # Quyền khai báo tại lúc đó, tách khỏi kết quả thật ở outcome.
        "declared_permission": {
            "decisions": declared,
            "policies": policy_set.refs,
            "policy_observed_at": policy_set.observed_at and policy_set.observed_at.isoformat(),
            "not_evaluated": list(UNEVALUATED_LAYERS),
        },
    }
    for draft in drafts:
        draft.evidence = {**common, **draft.evidence}
        if policy_set.relation == "after":
            draft.limitations.append("policy_snapshot_after_event")


class SignalRunner:
    """Đánh giá lại toàn bộ dataset. Chạy lại với cùng đầu vào không tạo bản ghi mới."""

    def __init__(self, session: Session, dataset: Dataset, normalizer_version: str) -> None:
        self.session = session
        self.repository = DatasetRepository(session, dataset.id)
        self.normalizer_version = normalizer_version
        self.store = SignalStore(session, dataset.id, CATEGORIES, DETAILS)
        self.summary = self.store.summary
        self._policy_sets: dict[tuple[UUID, datetime], PolicySet] = {}
        self._policy_times: dict[UUID, list[datetime]] = {}
        self._profiles: dict[UUID, list[BusinessProfile]] = {}
        self._inventory: list[tuple[datetime, UUID]] = []
        self._workloads: dict[tuple[UUID, UUID], list[WorkloadObservation]] = {}

    def run(self) -> dict[str, int]:
        """Commit theo từng lô."""
        self.store.lock()
        self._load_profiles()
        self._inventory = sorted(
            (observed_at, job_id)
            for job_id, observed_at in self.session.execute(
                select(WorkloadSnapshot.collection_job_id, func.min(WorkloadSnapshot.observed_at))
                .where(WorkloadSnapshot.dataset_id == self.repository.dataset_id)
                .group_by(WorkloadSnapshot.collection_job_id)
            )
        )
        self._run_configuration()
        self.session.commit()
        self._run_events()
        return dict(self.summary)

    def _run_configuration(self) -> None:
        now = datetime.now(UTC)
        latest_job = (
            select(IamPolicySnapshot.collection_job_id)
            .where(IamPolicySnapshot.dataset_id == self.repository.dataset_id)
            .order_by(IamPolicySnapshot.observed_at.desc())
            .limit(1)
            .scalar_subquery()
        )
        identities = self.session.scalars(
            select(Identity)
            .where(
                Identity.id.in_(
                    select(IamPolicySnapshot.identity_id).where(
                        IamPolicySnapshot.dataset_id == self.repository.dataset_id,
                        IamPolicySnapshot.collection_job_id.is_not_distinct_from(latest_job),
                    )
                )
            )
            .order_by(Identity.arn)
        ).all()
        rules = (EXCESSIVE_PERMISSION, INSUFFICIENT_CONTEXT)
        for identity in identities:
            subject = Subject(f"identity:{identity.id}", identity.id)
            current = self.store.current(rules, [subject.key]).get(subject.key, {})
            view, drafts = ProfileView(None), []
            if not is_service_linked(identity.arn):
                view = self._profile(identity.id, now)
                policy_set = load_policies(self.repository, identity.id, now)
                drafts = evaluate_configuration(policy_set, view, identity.arn.split(":")[1])
            for draft in drafts:
                draft.evidence = {"identity_arn": identity.arn, **draft.evidence}
            self._save(subject, drafts, rules, current, view)
            self.summary["identities_evaluated"] += 1

    def _run_events(self) -> None:
        event = NormalizedEvent
        after: tuple[datetime, UUID] | None = None
        while True:
            self.store.lock()
            query = (
                select(event, RawEvent.event_id, StsSession.candidate_instance_id, Identity.arn)
                .join(RawEvent, RawEvent.id == event.raw_event_id)
                .outerjoin(Identity, Identity.id == event.identity_id)
                .outerjoin(
                    StsSession,
                    (StsSession.dataset_id == event.dataset_id)
                    & (StsSession.session_ref == event.session_ref),
                )
                .where(
                    event.dataset_id == self.repository.dataset_id,
                    event.normalizer_version == self.normalizer_version,
                    event.event_source == "s3.amazonaws.com",
                    # IAM user, dịch vụ AWS... không phải NHI trong phạm vi MVP.
                    or_(
                        event.identity_id.is_not(None),
                        event.unknown_fields["identity_id"].astext != "not_role_session",
                    ),
                )
                .order_by(event.occurred_at, event.id)
                .limit(BATCH_SIZE)
            )
            if after:
                query = query.where(tuple_(event.occurred_at, event.id) > after)
            batch = self.session.execute(query).all()
            if not batch:
                self.session.commit()
                return
            current = self.store.current(EVENT_RULES, [f"event:{row[0].id}" for row in batch])
            for normalized, event_id, candidate, identity_arn in batch:
                self._evaluate_one(
                    normalized,
                    event_id,
                    candidate,
                    identity_arn,
                    current.get(f"event:{normalized.id}", {}),
                )
            after = (batch[-1][0].occurred_at, batch[-1][0].id)
            self.session.commit()

    def _evaluate_one(
        self,
        event: NormalizedEvent,
        event_id: UUID,
        candidate: str | None,
        identity_arn: str | None,
        current: Mapping[str, DetectionSignal],
    ) -> None:
        view, policy_set, observed = ProfileView(None), PolicySet(), []
        if event.identity_id:
            view = self._profile(event.identity_id, event.occurred_at)
            policy_set = self._policies(event.identity_id, event.occurred_at)
            observed = self._observed_workloads(event.identity_id, event.occurred_at)
        workload = self.session.get(Workload, event.workload_id) if event.workload_id else None
        context = analyze_context(
            EventContext(
                event.source_ip_address,
                event.vpc_endpoint_id,
                event.user_agent,
                workload.arn if workload else None,
                candidate,
            ),
            view.declared_context,
            observed,
        )
        drafts = evaluate_event(event, view, context, policy_set, identity_arn)
        for draft in drafts:
            draft.evidence["event_id"] = str(event_id)
        subject = Subject(f"event:{event.id}", event.identity_id, event.id)
        self._save(subject, drafts, EVENT_RULES, current, view)
        self.summary["events_evaluated"] += 1

    def _save(
        self,
        subject: Subject,
        drafts: list[SignalDraft],
        rules: tuple[str, ...],
        current: Mapping[str, DetectionSignal],
        view: ProfileView,
    ) -> None:
        profile_id = view.profile.id if view.profile else None
        self.store.save(subject, drafts, rules, current, view.ref, business_profile_id=profile_id)

    def _load_profiles(self) -> None:
        """Nạp một lần cho cả lượt chạy thay vì truy vấn theo từng sự kiện."""
        profiles = self.session.scalars(
            select(BusinessProfile)
            .where(BusinessProfile.dataset_id == self.repository.dataset_id)
            .options(selectinload(BusinessProfile.scopes))
        )
        for profile in profiles:
            self._profiles.setdefault(profile.identity_id, []).append(profile)

    def _profile(self, identity_id: UUID, at: datetime) -> ProfileView:
        profiles = self._profiles.get(identity_id, [])
        for profile in profiles:
            if is_effective(profile, at):
                return ProfileView(profile)
        draft = any(profile.status is ProfileStatus.DRAFT for profile in profiles)
        return ProfileView(None, "only_unapproved_profile" if draft else "no_approved_profile")

    def _policies(self, identity_id: UUID, at: datetime) -> PolicySet:
        """Lần chụp gần nhất trước hoặc đúng `at`, nếu không có thì lần đầu tiên sau đó."""
        if identity_id not in self._policy_times:
            self._policy_times[identity_id] = self.repository.policy_times(identity_id)
        times = self._policy_times[identity_id]
        if not times:
            return PolicySet()
        observed_at = times[max(bisect_right(times, at) - 1, 0)]
        key = (identity_id, observed_at)
        if key not in self._policy_sets:
            self._policy_sets[key] = load_policies(self.repository, identity_id, observed_at)
        relation = "before" if observed_at <= at else "after"
        return PolicySet(self._policy_sets[key].policies, observed_at, relation)

    def _observed_workloads(self, identity_id: UUID, at: datetime) -> list[WorkloadObservation]:
        if not self._inventory:
            return []
        position = bisect_right([moment for moment, _ in self._inventory], at)
        job_id = self._inventory[max(position - 1, 0)][1]
        key = (identity_id, job_id)
        if key not in self._workloads:
            rows = self.session.execute(
                select(Workload.arn, WorkloadSnapshot.ip_addresses)
                .join(WorkloadSnapshot, WorkloadSnapshot.workload_id == Workload.id)
                .where(
                    WorkloadSnapshot.identity_id == identity_id,
                    WorkloadSnapshot.collection_job_id == job_id,
                )
            )
            self._workloads[key] = [
                WorkloadObservation(arn, frozenset(ip for group in ips.values() for ip in group))
                for arn, ips in rows
            ]
        return self._workloads[key]
