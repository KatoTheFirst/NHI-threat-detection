"""Schema quan hệ.

Ba nhóm thông tin được giữ riêng: quan sát (identity, policy, workload, event),
hồ sơ do con người xác nhận (business profile) và suy luận (behavioral profile, signal, alert).
Các bảng suy luận mới chỉ có cấu trúc, chưa có thuật toán nào ghi vào.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import AccountId, Base, DatasetScoped, Sha256, dataset_fk, str_enum

ACCOUNT_CHECK = "account_id ~ '^[0-9]{12}$'"


class DataStatus(StrEnum):
    VERIFIED = "verified"  # AWS-Verified: đã đối chiếu với bản ghi sandbox
    SYNTHETIC = "synthetic"  # fixture tự tạo
    SIMULATED = "simulated"  # đầu ra của mô phỏng
    UNKNOWN = "unknown"  # chưa xác minh


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


class Coverage(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


class PolicyType(StrEnum):
    INLINE = "inline"
    MANAGED = "managed"
    TRUST = "trust"
    PERMISSIONS_BOUNDARY = "permissions_boundary"


class EventOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    DENIED = "denied"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ProfileStatus(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    RETIRED = "retired"


class ProfileOrigin(StrEnum):
    DECLARED = "declared"  # người dùng khai báo
    SUGGESTED = "suggested"  # phần mềm gợi ý từ dữ liệu quan sát, vẫn phải được duyệt


class SignalCategory(StrEnum):
    CONFIGURATION = "configuration"  # quyền khai báo dư thừa, chưa có hành vi nào
    ACTIVITY = "activity"  # thao tác đã được ghi nhận
    CONTEXT = "context"  # nguồn gốc hoặc độ đầy đủ của ngữ cảnh
    BEHAVIOR = "behavior"  # khác với lịch sử của chính identity


class Confidence(StrEnum):
    """Mức chắc chắn của chính nhận định trong tín hiệu, không phải khả năng bị tấn công."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SignalResult(StrEnum):
    MATCH = "match"
    NO_MATCH = "no_match"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    UNKNOWN = "unknown"


class ActionStatus(StrEnum):
    MAPPED = "mapped"
    UNSUPPORTED = "unsupported"  # chưa có ánh xạ đã đối chiếu với tài liệu AWS


class ObjectStatus(StrEnum):
    PROCESSED = "processed"
    REJECTED = "rejected"  # nội dung hỏng, đọc lại cũng không khác


class Classification(StrEnum):
    SUSPECTED_NHI_ABUSE = "suspected_nhi_abuse"
    BUSINESS_SCOPE_VIOLATION = "business_scope_violation"  # AWS đã cho phép
    ATTEMPTED_SCOPE_VIOLATION = "attempted_scope_violation"  # bị từ chối hoặc lỗi
    CONTEXT_MISMATCH = "context_mismatch"
    BEHAVIORAL_ANOMALY = "behavioral_anomaly"
    CONFIGURATION_EXPOSURE = "configuration_exposure"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class AlertPriority(StrEnum):
    """Thứ tự nên xem xét, không phải xác suất bị tấn công."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class AlertResolution(StrEnum):
    """Kết luận của người phân tích khi đóng cảnh báo."""

    CONFIRMED_ABUSE = "confirmed_abuse"
    LEGITIMATE = "legitimate"
    CONFIGURATION_FIXED = "configuration_fixed"
    INCONCLUSIVE = "inconclusive"


class AlertStatus(StrEnum):
    OPEN = "open"
    REVIEWING = "reviewing"
    CLOSED = "closed"


class Dataset(Base):
    """Tập dữ liệu cùng nguồn gốc. Chỉ được là verified khi có tham chiếu kiểm chứng."""

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint(
            "data_status <> 'verified' OR length(trim(coalesce(verification_ref, ''))) > 0",
            name="verified_needs_ref",
        ),
    )

    name: Mapped[str] = mapped_column(String(128), unique=True)
    data_status: Mapped[DataStatus] = mapped_column(
        str_enum(DataStatus, "data_status"),
        default=DataStatus.UNKNOWN,
        server_default=DataStatus.UNKNOWN.value,
    )
    verification_ref: Mapped[str | None] = mapped_column(String(512))


class CollectionJob(DatasetScoped, Base):
    __tablename__ = "collection_jobs"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        CheckConstraint(
            "received_count >= 0 AND inserted_count >= 0 AND duplicate_count >= 0 "
            "AND conflict_count >= 0 AND rejected_count >= 0",
            name="counts_non_negative",
        ),
        CheckConstraint("finished_at >= started_at", name="finished_after_started"),
    )

    source: Mapped[str] = mapped_column(String(64))
    status: Mapped[JobStatus] = mapped_column(
        str_enum(JobStatus, "status"), default=JobStatus.PENDING
    )
    coverage: Mapped[Coverage] = mapped_column(
        str_enum(Coverage, "coverage"), default=Coverage.UNKNOWN
    )
    checkpoint: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    received_count: Mapped[int] = mapped_column(default=0)
    inserted_count: Mapped[int] = mapped_column(default=0)
    duplicate_count: Mapped[int] = mapped_column(default=0)
    conflict_count: Mapped[int] = mapped_column(default=0)
    rejected_count: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    # Báo cáo chi tiết: Region, tệp, lý do từ chối, số sự kiện đến muộn. Không chứa giá trị log.
    details: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))


class CollectionCheckpoint(DatasetScoped, Base):
    """Ngày UTC mà lần thu thập sau bắt đầu lại, tính cho từng tiền tố log."""

    __tablename__ = "collection_checkpoints"
    __table_args__ = (UniqueConstraint("dataset_id", "bucket", "prefix"),)

    bucket: Mapped[str] = mapped_column(String(255))
    prefix: Mapped[str] = mapped_column(String(1024))
    resume_date: Mapped[date]
    updated_at: Mapped[datetime]


class CollectedObject(DatasetScoped, Base):
    """Tệp log đã xử lý xong. Ghi cùng transaction với các sự kiện của tệp."""

    __tablename__ = "collected_objects"
    __table_args__ = (
        UniqueConstraint("dataset_id", "bucket", "object_key", "etag"),
        dataset_fk("collection_job_id", "collection_jobs"),
    )

    collection_job_id: Mapped[uuid.UUID]
    bucket: Mapped[str] = mapped_column(String(255))
    object_key: Mapped[str] = mapped_column(String(1024))
    etag: Mapped[str] = mapped_column(String(128))
    status: Mapped[ObjectStatus] = mapped_column(str_enum(ObjectStatus, "status"))
    reason: Mapped[str | None] = mapped_column(String(64))


class Identity(DatasetScoped, Base):
    """IAM role. Tên role chỉ để hiển thị.

    ARN được dùng lại khi role bị xóa rồi tạo lại cùng tên, nên unique ID của IAM (AROA...)
    cũng nằm trong khóa. Unique ID chưa biết được coi là một giá trị riêng.
    """

    __tablename__ = "identities"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint(
            "dataset_id", "account_id", "arn", "aws_unique_id", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint(ACCOUNT_CHECK, name="account_id_format"),
        CheckConstraint(
            "split_part(arn, ':', 3) = 'iam' AND split_part(arn, ':', 5) = account_id "
            "AND starts_with(split_part(arn, ':', 6), 'role/')",
            name="arn_is_role_in_account",
        ),
    )

    account_id: Mapped[str] = mapped_column(AccountId)
    arn: Mapped[str] = mapped_column(String(2048))
    aws_unique_id: Mapped[str | None] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(64))


class IamPolicySnapshot(DatasetScoped, Base):
    """Nội dung policy tại một thời điểm quan sát. Không khẳng định quyền hiệu lực."""

    __tablename__ = "iam_policy_snapshots"
    __table_args__ = (
        dataset_fk("identity_id", "identities"),
        dataset_fk("collection_job_id", "collection_jobs"),
        UniqueConstraint(
            "dataset_id", "identity_id", "policy_type", "policy_name", "policy_arn", "observed_at",
            name="uq_iam_policy_snapshots_observation",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "(document IS NULL) = (document_sha256 IS NULL)", name="document_with_digest"
        ),
    )  # fmt: skip

    identity_id: Mapped[uuid.UUID]
    collection_job_id: Mapped[uuid.UUID | None]
    policy_type: Mapped[PolicyType] = mapped_column(str_enum(PolicyType, "policy_type"))
    policy_name: Mapped[str] = mapped_column(String(128))
    policy_arn: Mapped[str | None] = mapped_column(String(2048))
    policy_version: Mapped[str | None] = mapped_column(String(32))
    # NULL: policy có gắn nhưng không đọc được nội dung, tức chưa biết.
    document: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    document_sha256: Mapped[str | None] = mapped_column(Sha256)
    observed_at: Mapped[datetime]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Workload(DatasetScoped, Base):
    """EC2 instance. Role của instance đổi theo thời gian nên nằm ở WorkloadSnapshot."""

    __tablename__ = "workloads"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("dataset_id", "account_id", "arn"),
        CheckConstraint(ACCOUNT_CHECK, name="account_id_format"),
        CheckConstraint(
            "split_part(arn, ':', 3) = 'ec2' AND split_part(arn, ':', 5) = account_id "
            "AND starts_with(split_part(arn, ':', 6), 'instance/')",
            name="arn_is_instance_in_account",
        ),
    )

    account_id: Mapped[str] = mapped_column(AccountId)
    arn: Mapped[str] = mapped_column(String(2048))
    name: Mapped[str | None] = mapped_column(String(256))


class InstanceProfileSnapshot(DatasetScoped, Base):
    """Instance profile và role bên trong tại một thời điểm quan sát."""

    __tablename__ = "instance_profile_snapshots"
    __table_args__ = (
        UniqueConstraint("collection_job_id", "arn"),
        dataset_fk("collection_job_id", "collection_jobs"),
        dataset_fk("identity_id", "identities"),
    )

    collection_job_id: Mapped[uuid.UUID]
    observed_at: Mapped[datetime]
    arn: Mapped[str] = mapped_column(String(2048))
    aws_unique_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    identity_id: Mapped[uuid.UUID | None]


class WorkloadSnapshot(DatasetScoped, Base):
    """Instance, instance profile và role quan sát được trong cùng một lần thu thập.

    Nhiều workload có thể cùng identity_id. identity_id trống thì role_link cho biết lý do.
    """

    __tablename__ = "workload_snapshots"
    __table_args__ = (
        UniqueConstraint("collection_job_id", "workload_id"),
        dataset_fk("collection_job_id", "collection_jobs"),
        dataset_fk("workload_id", "workloads"),
        dataset_fk("identity_id", "identities"),
        CheckConstraint(
            "(role_link = 'observed') = (identity_id IS NOT NULL)", name="role_link_matches"
        ),
        Index(None, "dataset_id", "identity_id", "observed_at"),
    )

    collection_job_id: Mapped[uuid.UUID]
    workload_id: Mapped[uuid.UUID]
    observed_at: Mapped[datetime]
    region: Mapped[str] = mapped_column(String(32))
    state: Mapped[str | None] = mapped_column(String(32))
    vpc_id: Mapped[str | None] = mapped_column(String(64))
    subnet_id: Mapped[str | None] = mapped_column(String(64))
    ip_addresses: Mapped[dict]
    tags: Mapped[dict]
    instance_profile_arn: Mapped[str | None] = mapped_column(String(2048))
    instance_profile_unique_id: Mapped[str | None] = mapped_column(String(128))
    identity_id: Mapped[uuid.UUID | None]
    role_link: Mapped[str] = mapped_column(String(32))


class StsSession(DatasetScoped, Base):
    """Phiên STS của một role, suy từ sessionIssuer trong CloudTrail.

    issued_to_workload_id: instance được cấp credential theo CloudTrail. Đây không phải bằng
    chứng yêu cầu xuất phát từ instance đó, vì credential có thể bị mang đi nơi khác.
    candidate_instance_id: chỉ suy từ tên phiên, chưa đủ để kết luận.
    """

    __tablename__ = "sts_sessions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "session_ref"),
        dataset_fk("identity_id", "identities"),
        dataset_fk("issued_to_workload_id", "workloads"),
        CheckConstraint("last_event_at >= first_event_at", name="event_range"),
    )

    session_ref: Mapped[str] = mapped_column(String(128))
    identity_id: Mapped[uuid.UUID]
    session_created_at: Mapped[datetime | None]
    candidate_instance_id: Mapped[str | None] = mapped_column(String(32))
    issued_to_workload_id: Mapped[uuid.UUID | None]
    first_event_at: Mapped[datetime]
    last_event_at: Mapped[datetime]


class RawEvent(DatasetScoped, Base):
    """Sự kiện như đã nhận. Khóa chống trùng là (dataset, account nhận, event ID)."""

    __tablename__ = "raw_events"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("dataset_id", "account_id", "event_id", name="uq_raw_events_dedup"),
        dataset_fk("collection_job_id", "collection_jobs"),
        CheckConstraint(ACCOUNT_CHECK, name="account_id_format"),
        Index(None, "dataset_id", "occurred_at"),
    )

    account_id: Mapped[str] = mapped_column(AccountId)
    event_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime] = mapped_column(server_default=func.now())
    source: Mapped[str] = mapped_column(String(64))
    source_ref: Mapped[str] = mapped_column(String(2048))
    collection_job_id: Mapped[uuid.UUID | None]
    payload: Mapped[dict]
    payload_sha256: Mapped[str] = mapped_column(Sha256)


class NormalizedEvent(DatasetScoped, Base):
    """Trường bảo mật trích từ một raw event. Nguồn gốc truy qua raw_event_id.

    Trường để trống nghĩa là chưa xác định được, unknown_fields ghi lý do.
    workload_id là instance được cấp credential của phiên, xem StsSession.
    """

    __tablename__ = "normalized_events"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("raw_event_id", "normalizer_version"),
        dataset_fk("raw_event_id", "raw_events"),
        dataset_fk("identity_id", "identities"),
        dataset_fk("workload_id", "workloads"),
        ForeignKeyConstraint(
            ["dataset_id", "session_ref"],
            ["sts_sessions.dataset_id", "sts_sessions.session_ref"],
        ),
        Index(None, "dataset_id", "identity_id", "occurred_at"),
        Index(None, "dataset_id", "session_ref", "occurred_at"),
    )

    raw_event_id: Mapped[uuid.UUID]
    normalizer_version: Mapped[str] = mapped_column(String(32))
    identity_id: Mapped[uuid.UUID | None]
    workload_id: Mapped[uuid.UUID | None]
    session_ref: Mapped[str | None] = mapped_column(String(128))  # đã giả danh hóa
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime]
    event_source: Mapped[str | None] = mapped_column(String(128))
    event_name: Mapped[str | None] = mapped_column(String(128))
    region: Mapped[str | None] = mapped_column(String(32))
    bucket: Mapped[str | None] = mapped_column(String(255))
    object_key: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[EventOutcome] = mapped_column(
        str_enum(EventOutcome, "outcome"), default=EventOutcome.UNKNOWN
    )
    error_code: Mapped[str | None] = mapped_column(String(1024))
    event_category: Mapped[str | None] = mapped_column(String(32))
    user_identity_type: Mapped[str | None] = mapped_column(String(64))
    principal_arn: Mapped[str | None] = mapped_column(String(2048))
    source_ip_address: Mapped[str | None] = mapped_column(String(255))  # có thể là tên dịch vụ
    user_agent: Mapped[str | None] = mapped_column(Text)
    vpc_endpoint_id: Mapped[str | None] = mapped_column(String(128))
    action_status: Mapped[ActionStatus] = mapped_column(
        str_enum(ActionStatus, "action_status"),
        default=ActionStatus.UNSUPPORTED,
        server_default=ActionStatus.UNSUPPORTED.value,
    )
    # [{"action": "s3:GetObject", "resource_arn": "..." | null}]
    iam_actions: Mapped[list] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_name: Mapped[str | None] = mapped_column(Text)
    resource_arn: Mapped[str | None] = mapped_column(Text)
    # {"tên trường": "lý do chưa biết"}
    unknown_fields: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))


class BusinessProfile(DatasetScoped, Base):
    """Phạm vi nghiệp vụ do con người khai báo và duyệt theo phiên bản."""

    __tablename__ = "business_profiles"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("identity_id", "version"),
        dataset_fk("identity_id", "identities"),
        CheckConstraint("version > 0", name="version_positive"),
        # Khoảng rỗng dành cho hồ sơ bị thu hồi trước khi có hiệu lực.
        CheckConstraint("valid_to >= valid_from", name="valid_range"),
        CheckConstraint("revision > 0", name="revision_positive"),
        ExcludeConstraint(
            ("identity_id", "="),
            (func.tstzrange(text("valid_from"), text("valid_to")), "&&"),
            where=text("status <> 'draft'"),
            using="gist",
            name="ex_business_profiles_effective_period",
        ),
        CheckConstraint(
            "status = 'draft' OR (approver_ref IS NOT NULL AND approved_at IS NOT NULL "
            "AND valid_from IS NOT NULL)",
            name="approval_recorded",
        ),
    )

    identity_id: Mapped[uuid.UUID]
    version: Mapped[int]
    status: Mapped[ProfileStatus] = mapped_column(
        str_enum(ProfileStatus, "status"), default=ProfileStatus.DRAFT
    )
    purpose: Mapped[str] = mapped_column(Text)
    approver_ref: Mapped[str | None] = mapped_column(String(128))
    approved_at: Mapped[datetime | None]
    valid_from: Mapped[datetime | None]
    valid_to: Mapped[datetime | None]
    # Tăng mỗi lần sửa, để người duyệt không duyệt nhầm nội dung vừa bị thay.
    revision: Mapped[int] = mapped_column(default=1, server_default=text("1"))
    origin: Mapped[ProfileOrigin] = mapped_column(
        str_enum(ProfileOrigin, "origin"),
        default=ProfileOrigin.DECLARED,
        server_default=ProfileOrigin.DECLARED.value,
    )
    # Căn cứ của gợi ý, giữ riêng khỏi phần người dùng xác nhận.
    suggestion_basis: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    expected_workloads: Mapped[list] = mapped_column(
        default=list, server_default=text("'[]'::jsonb")
    )
    approved_cidrs: Mapped[list] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    approved_vpc_endpoints: Mapped[list] = mapped_column(
        default=list, server_default=text("'[]'::jsonb")
    )
    expected_user_agents: Mapped[list] = mapped_column(
        default=list, server_default=text("'[]'::jsonb")
    )
    scopes: Mapped[list["ProfileScope"]] = relationship(
        cascade="all, delete-orphan", order_by="ProfileScope.position"
    )


class ProfileScope(Base):
    """Một tổ hợp được phép. Giữ nguyên cả dòng, không ghép chéo các dòng với nhau."""

    __tablename__ = "profile_scopes"
    __table_args__ = (
        CheckConstraint(
            "(utc_hour_start IS NULL) = (utc_hour_end IS NULL) "
            "AND utc_hour_start BETWEEN 0 AND 23 AND utc_hour_end BETWEEN 1 AND 24",
            name="utc_hours",
        ),
    )

    business_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    workload_arn: Mapped[str | None] = mapped_column(String(2048))
    action: Mapped[str] = mapped_column(String(128))
    bucket: Mapped[str] = mapped_column(String(255))
    prefix: Mapped[str] = mapped_column(Text, default="")
    utc_hour_start: Mapped[int | None]
    utc_hour_end: Mapped[int | None]


class BehavioralProfile(DatasetScoped, Base):
    """Baseline hành vi học từ [window_start, window_end). Không phải sự cho phép.

    segment tách các workload dùng chung role. Bản đã duyệt chỉ áp dụng cho sự kiện trong
    [effective_from, effective_to), luôn nằm sau giai đoạn học.
    """

    __tablename__ = "behavioral_profiles"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("identity_id", "segment", "version"),
        dataset_fk("identity_id", "identities"),
        dataset_fk("workload_id", "workloads"),
        CheckConstraint("window_end > window_start", name="window_range"),
        CheckConstraint("sample_count >= 0", name="sample_count_non_negative"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "status = 'draft' OR (approver_ref IS NOT NULL AND approved_at IS NOT NULL "
            "AND effective_from IS NOT NULL)",
            name="approval_recorded",
        ),
        CheckConstraint("effective_from >= window_end", name="effective_after_learning"),
        CheckConstraint("effective_to >= effective_from", name="effective_range"),
        ExcludeConstraint(
            ("identity_id", "="),
            ("segment", "="),
            (func.tstzrange(text("effective_from"), text("effective_to")), "&&"),
            where=text("status <> 'draft'"),
            using="gist",
            name="ex_behavioral_profiles_effective_period",
        ),
    )

    identity_id: Mapped[uuid.UUID]
    segment: Mapped[str] = mapped_column(String(64))
    workload_id: Mapped[uuid.UUID | None]
    version: Mapped[int]
    status: Mapped[ProfileStatus] = mapped_column(
        str_enum(ProfileStatus, "status"), default=ProfileStatus.DRAFT
    )
    model_version: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict]
    window_start: Mapped[datetime]
    window_end: Mapped[datetime]
    sample_count: Mapped[int]
    # complete chỉ khi người vận hành xác nhận log của giai đoạn học đầy đủ.
    coverage: Mapped[Coverage] = mapped_column(
        str_enum(Coverage, "coverage"), default=Coverage.UNKNOWN
    )
    features: Mapped[dict]
    learning_input: Mapped[dict]
    excluded: Mapped[dict]
    content_digest: Mapped[str] = mapped_column(Sha256)
    approver_ref: Mapped[str | None] = mapped_column(String(128))
    approved_at: Mapped[datetime | None]
    effective_from: Mapped[datetime | None]
    effective_to: Mapped[datetime | None]


alert_signals = Table(
    "alert_signals",
    Base.metadata,
    Column("dataset_id", Uuid, nullable=False),
    Column("alert_id", Uuid, primary_key=True),
    Column("signal_id", Uuid, primary_key=True),
    dataset_fk("alert_id", "alerts"),
    dataset_fk("signal_id", "detection_signals"),
)


class DetectionSignal(DatasetScoped, Base):
    """Kết quả một quy tắc trên một sự kiện, một khung giờ hoặc một identity.

    Đánh giá lại với đầu vào mới tạo bản ghi có input_revision lớn hơn, bản cũ được giữ.
    """

    __tablename__ = "detection_signals"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint(
            "dataset_id", "subject_key", "rule_id", "rule_version", "input_revision",
            name="uq_detection_signals_evaluation",
        ),
        dataset_fk("normalized_event_id", "normalized_events"),
        dataset_fk("business_profile_id", "business_profiles"),
        dataset_fk("behavioral_profile_id", "behavioral_profiles"),
        dataset_fk("identity_id", "identities"),
        CheckConstraint(
            "normalized_event_id IS NOT NULL OR identity_id IS NOT NULL", name="has_subject"
        ),
        CheckConstraint(
            "category <> 'configuration' OR normalized_event_id IS NULL",
            name="configuration_has_no_event",
        ),
        CheckConstraint(
            "category <> 'activity' OR normalized_event_id IS NOT NULL", name="activity_has_event"
        ),
        CheckConstraint("jsonb_typeof(reasons) = 'array'", name="reasons_is_array"),
        CheckConstraint("result = 'no_match' OR reasons <> '[]'::jsonb", name="reasons_required"),
    )  # fmt: skip

    # "event:<id>", "identity:<id>", "window:..." hoặc "baseline:...".
    subject_key: Mapped[str] = mapped_column(String(255))
    normalized_event_id: Mapped[uuid.UUID | None]
    identity_id: Mapped[uuid.UUID | None]
    business_profile_id: Mapped[uuid.UUID | None]
    behavioral_profile_id: Mapped[uuid.UUID | None]
    category: Mapped[SignalCategory] = mapped_column(str_enum(SignalCategory, "category"))
    rule_id: Mapped[str] = mapped_column(String(64))
    rule_version: Mapped[str] = mapped_column(String(32))
    input_revision: Mapped[int] = mapped_column(default=1)
    content_digest: Mapped[str] = mapped_column(Sha256)
    result: Mapped[SignalResult] = mapped_column(str_enum(SignalResult, "result"))
    confidence: Mapped[Confidence | None] = mapped_column(str_enum(Confidence, "confidence"))
    reasons: Mapped[list] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    evidence: Mapped[dict] = mapped_column(default=dict, server_default=text("'{}'::jsonb"))
    limitations: Mapped[list] = mapped_column(default=list, server_default=text("'[]'::jsonb"))


class Incident(DatasetScoped, Base):
    """Các cảnh báo cùng danh tính, cùng phiên và cùng ngày UTC. Giá trị suy từ các cảnh báo."""

    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("dataset_id", "group_key"),
        dataset_fk("identity_id", "identities"),
        CheckConstraint("last_event_at >= first_event_at", name="event_range"),
        Index(None, "dataset_id", "last_event_at"),
    )

    identity_id: Mapped[uuid.UUID]
    group_key: Mapped[str] = mapped_column(String(256))
    session_ref: Mapped[str | None] = mapped_column(String(128))
    classification: Mapped[Classification] = mapped_column(
        str_enum(Classification, "classification")
    )
    priority: Mapped[AlertPriority] = mapped_column(str_enum(AlertPriority, "priority"))
    alert_count: Mapped[int]
    first_event_at: Mapped[datetime]
    last_event_at: Mapped[datetime]
    is_current: Mapped[bool] = mapped_column(default=True)


alert_events = Table(
    "alert_events",
    Base.metadata,
    Column("dataset_id", Uuid, nullable=False),
    Column("alert_id", Uuid, primary_key=True),
    Column("normalized_event_id", Uuid, primary_key=True),
    dataset_fk("alert_id", "alerts"),
    dataset_fk("normalized_event_id", "normalized_events"),
)


class Alert(DatasetScoped, Base):
    """Nhóm tín hiệu cần người xem xét. Không phải kết luận tấn công.

    is_current là False khi dữ liệu mới không còn ủng hộ cảnh báo. Bản ghi vẫn được giữ.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("dataset_id", "id"),
        UniqueConstraint("dataset_id", "group_key"),
        dataset_fk("identity_id", "identities"),
        dataset_fk("incident_id", "incidents"),
        CheckConstraint("revision > 0", name="revision_positive"),
        CheckConstraint("last_event_at >= first_event_at", name="event_range"),
        CheckConstraint(
            "(status = 'closed') = (resolution IS NOT NULL)", name="closed_has_resolution"
        ),
        Index(None, "dataset_id", "status", "last_event_at"),
    )

    identity_id: Mapped[uuid.UUID | None]
    incident_id: Mapped[uuid.UUID | None]
    group_key: Mapped[str] = mapped_column(String(256))
    title: Mapped[str] = mapped_column(String(256))
    classification: Mapped[Classification] = mapped_column(
        str_enum(Classification, "classification")
    )
    priority: Mapped[AlertPriority] = mapped_column(str_enum(AlertPriority, "priority"))
    confidence: Mapped[Confidence | None] = mapped_column(str_enum(Confidence, "confidence"))
    status: Mapped[AlertStatus] = mapped_column(
        str_enum(AlertStatus, "status"), default=AlertStatus.OPEN
    )
    resolution: Mapped[AlertResolution | None] = mapped_column(
        str_enum(AlertResolution, "resolution")
    )
    is_current: Mapped[bool] = mapped_column(default=True)
    # Tăng khi bằng chứng hoặc trạng thái đổi, để người xử lý không ghi đè lên bản chưa xem.
    revision: Mapped[int] = mapped_column(default=1)
    engine_version: Mapped[str] = mapped_column(String(32))
    content_digest: Mapped[str] = mapped_column(Sha256)
    event_count: Mapped[int]
    evidence: Mapped[dict]
    limitations: Mapped[list]
    recommendations: Mapped[list]
    first_event_at: Mapped[datetime]
    last_event_at: Mapped[datetime]
    signals: Mapped[list[DetectionSignal]] = relationship(
        secondary=alert_signals,
        primaryjoin=lambda: Alert.id == alert_signals.c.alert_id,
        secondaryjoin=lambda: DetectionSignal.id == alert_signals.c.signal_id,
        viewonly=True,
    )


class AlertHistory(DatasetScoped, Base):
    """Nhật ký chỉ thêm, gồm thay đổi bằng chứng do hệ thống và trạng thái do con người."""

    __tablename__ = "alert_history"
    __table_args__ = (
        dataset_fk("alert_id", "alerts"),
        Index(None, "alert_id", "revision"),
    )

    alert_id: Mapped[uuid.UUID]
    revision: Mapped[int]
    kind: Mapped[str] = mapped_column(String(32))  # created, evidence, status
    actor_ref: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime]
    # Trạng thái, phân loại, ưu tiên, kết luận và bằng chứng sau thay đổi.
    snapshot: Mapped[dict]


class SystemSettings(Base):
    """Một dòng duy nhất, tạo sẵn trong migration. Không chứa bí mật."""

    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint("id = '00000000-0000-0000-0000-000000000001'", name="singleton"),
        CheckConstraint("collection_mode IN ('offline', 'aws')", name="collection_mode"),
        CheckConstraint("app_mode IN ('demo', 'live')", name="app_mode"),
    )
    SINGLETON = uuid.UUID(int=1)

    # Chế độ sở hữu database này, gán một lần khi khởi tạo.
    app_mode: Mapped[str | None] = mapped_column(String(16))
    collection_mode: Mapped[str] = mapped_column(String(16))
    baseline: Mapped[dict]
    revision: Mapped[int]
    updated_by: Mapped[str | None] = mapped_column(String(128))
    updated_at: Mapped[datetime | None]


class DetectionRun(DatasetScoped, Base):
    """Một lần chạy Detection Engine. fingerprint tóm tắt đầu vào để biết khi nào cần chạy lại."""

    __tablename__ = "detection_runs"
    __table_args__ = (Index(None, "dataset_id", "started_at"),)

    trigger: Mapped[str] = mapped_column(String(32))  # worker hoặc manual
    status: Mapped[JobStatus] = mapped_column(str_enum(JobStatus, "status"))
    fingerprint: Mapped[str] = mapped_column(Sha256)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[dict]


class WorkerStatus(Base):
    """Nhịp gần nhất của mỗi worker, dùng cho health check và dashboard."""

    __tablename__ = "worker_status"
    id = None  # khóa chính là tên worker

    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    beat_at: Mapped[datetime]
    state: Mapped[str] = mapped_column(String(16))  # idle, running, paused, error
    detail: Mapped[str | None] = mapped_column(String(128))
