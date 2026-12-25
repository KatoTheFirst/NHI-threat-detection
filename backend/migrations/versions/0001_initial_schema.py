"""initial schema

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datasets",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "data_status",
            sa.Enum(
                "verified",
                "synthetic",
                "simulated",
                "unknown",
                name="data_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="unknown",
            nullable=False,
        ),
        sa.Column("verification_ref", sa.String(length=512), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "data_status <> 'verified' OR length(trim(coalesce(verification_ref, ''))) > 0",
            name=op.f("ck_datasets_verified_needs_ref"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint("name", name=op.f("uq_datasets_name")),
    )
    op.create_table(
        "collection_jobs",
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "running",
                "succeeded",
                "partial",
                "failed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "coverage",
            sa.Enum(
                "complete",
                "partial",
                "unknown",
                name="coverage",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("checkpoint", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_count", sa.Integer(), nullable=False),
        sa.Column("inserted_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("conflict_count", sa.Integer(), nullable=False),
        sa.Column("rejected_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "finished_at >= started_at", name=op.f("ck_collection_jobs_finished_after_started")
        ),
        sa.CheckConstraint(
            "received_count >= 0 AND inserted_count >= 0 AND duplicate_count >= 0 AND conflict_count >= 0 AND rejected_count >= 0",
            name=op.f("ck_collection_jobs_counts_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_collection_jobs_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collection_jobs")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_collection_jobs_dataset_id_id")),
    )
    op.create_table(
        "identities",
        sa.Column("account_id", sa.String(length=12), nullable=False),
        sa.Column("arn", sa.String(length=2048), nullable=False),
        sa.Column("aws_unique_id", sa.String(length=128), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "account_id ~ '^[0-9]{12}$'", name=op.f("ck_identities_account_id_format")
        ),
        sa.CheckConstraint(
            "split_part(arn, ':', 3) = 'iam' AND split_part(arn, ':', 5) = account_id AND starts_with(split_part(arn, ':', 6), 'role/')",
            name=op.f("ck_identities_arn_is_role_in_account"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_identities_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_identities")),
        sa.UniqueConstraint(
            "dataset_id",
            "account_id",
            "arn",
            "aws_unique_id",
            name=op.f("uq_identities_dataset_id_account_id_arn_aws_unique_id"),
            postgresql_nulls_not_distinct=True,
        ),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_identities_dataset_id_id")),
    )
    op.create_table(
        "workloads",
        sa.Column("account_id", sa.String(length=12), nullable=False),
        sa.Column("arn", sa.String(length=2048), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=True),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "account_id ~ '^[0-9]{12}$'", name=op.f("ck_workloads_account_id_format")
        ),
        sa.CheckConstraint(
            "split_part(arn, ':', 3) = 'ec2' AND split_part(arn, ':', 5) = account_id AND starts_with(split_part(arn, ':', 6), 'instance/')",
            name=op.f("ck_workloads_arn_is_instance_in_account"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_workloads_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workloads")),
        sa.UniqueConstraint(
            "dataset_id", "account_id", "arn", name=op.f("uq_workloads_dataset_id_account_id_arn")
        ),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_workloads_dataset_id_id")),
    )
    op.create_table(
        "alerts",
        sa.Column("identity_id", sa.Uuid(), nullable=True),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "reviewing",
                "closed",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("first_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("last_event_at >= first_event_at", name=op.f("ck_alerts_event_range")),
        sa.CheckConstraint("revision > 0", name=op.f("ck_alerts_revision_positive")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_alerts_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], name=op.f("fk_alerts_dataset_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alerts")),
        sa.UniqueConstraint("dataset_id", "group_key", name=op.f("uq_alerts_dataset_id_group_key")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_alerts_dataset_id_id")),
    )
    op.create_index(
        op.f("ix_alerts_dataset_id_status_last_event_at"),
        "alerts",
        ["dataset_id", "status", "last_event_at"],
        unique=False,
    )
    op.create_table(
        "behavioral_profiles",
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("model_version", sa.String(length=32), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column(
            "coverage",
            sa.Enum(
                "complete",
                "partial",
                "unknown",
                name="coverage",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "sample_count >= 0", name=op.f("ck_behavioral_profiles_sample_count_non_negative")
        ),
        sa.CheckConstraint(
            "window_end > window_start", name=op.f("ck_behavioral_profiles_window_range")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_behavioral_profiles_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_behavioral_profiles_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_behavioral_profiles")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_behavioral_profiles_dataset_id_id")),
        sa.UniqueConstraint(
            "identity_id",
            "model_version",
            "window_start",
            "window_end",
            name="uq_behavioral_profiles_window",
        ),
    )
    op.create_table(
        "business_profiles",
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "approved",
                "retired",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("approver_ref", sa.String(length=128), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status = 'draft' OR (approver_ref IS NOT NULL AND approved_at IS NOT NULL AND valid_from IS NOT NULL)",
            name=op.f("ck_business_profiles_approval_recorded"),
        ),
        sa.CheckConstraint("valid_to > valid_from", name=op.f("ck_business_profiles_valid_range")),
        sa.CheckConstraint("version > 0", name=op.f("ck_business_profiles_version_positive")),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_business_profiles_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_business_profiles_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_business_profiles")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_business_profiles_dataset_id_id")),
        sa.UniqueConstraint(
            "identity_id", "version", name=op.f("uq_business_profiles_identity_id_version")
        ),
    )
    op.create_table(
        "iam_policy_snapshots",
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("collection_job_id", sa.Uuid(), nullable=True),
        sa.Column(
            "policy_type",
            sa.Enum(
                "inline",
                "managed",
                "trust",
                "permissions_boundary",
                name="policy_type",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("policy_name", sa.String(length=128), nullable=False),
        sa.Column("policy_arn", sa.String(length=2048), nullable=True),
        sa.Column("policy_version", sa.String(length=32), nullable=True),
        sa.Column("document", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("document_sha256", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "collection_job_id"],
            ["collection_jobs.dataset_id", "collection_jobs.id"],
            name=op.f("fk_iam_policy_snapshots_dataset_id_collection_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_iam_policy_snapshots_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_iam_policy_snapshots_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_iam_policy_snapshots")),
        sa.UniqueConstraint(
            "dataset_id",
            "identity_id",
            "policy_type",
            "policy_name",
            "observed_at",
            name="uq_iam_policy_snapshots_observation",
        ),
    )
    op.create_table(
        "raw_events",
        sa.Column("account_id", sa.String(length=12), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_ref", sa.String(length=2048), nullable=False),
        sa.Column("collection_job_id", sa.Uuid(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "account_id ~ '^[0-9]{12}$'", name=op.f("ck_raw_events_account_id_format")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "collection_job_id"],
            ["collection_jobs.dataset_id", "collection_jobs.id"],
            name=op.f("fk_raw_events_dataset_id_collection_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_raw_events_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_raw_events")),
        sa.UniqueConstraint("dataset_id", "account_id", "event_id", name="uq_raw_events_dedup"),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_raw_events_dataset_id_id")),
    )
    op.create_index(
        op.f("ix_raw_events_dataset_id_occurred_at"),
        "raw_events",
        ["dataset_id", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "normalized_events",
        sa.Column("raw_event_id", sa.Uuid(), nullable=False),
        sa.Column("normalizer_version", sa.String(length=32), nullable=False),
        sa.Column("identity_id", sa.Uuid(), nullable=True),
        sa.Column("workload_id", sa.Uuid(), nullable=True),
        sa.Column("session_ref", sa.String(length=128), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_source", sa.String(length=128), nullable=False),
        sa.Column("event_name", sa.String(length=128), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=True),
        sa.Column("bucket", sa.String(length=255), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=True),
        sa.Column(
            "outcome",
            sa.Enum(
                "succeeded",
                "denied",
                "failed",
                "unknown",
                name="outcome",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_normalized_events_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "raw_event_id"],
            ["raw_events.dataset_id", "raw_events.id"],
            name=op.f("fk_normalized_events_dataset_id_raw_event_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "workload_id"],
            ["workloads.dataset_id", "workloads.id"],
            name=op.f("fk_normalized_events_dataset_id_workload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_normalized_events_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_normalized_events")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_normalized_events_dataset_id_id")),
        sa.UniqueConstraint(
            "raw_event_id",
            "normalizer_version",
            name=op.f("uq_normalized_events_raw_event_id_normalizer_version"),
        ),
    )
    op.create_index(
        op.f("ix_normalized_events_dataset_id_identity_id_occurred_at"),
        "normalized_events",
        ["dataset_id", "identity_id", "occurred_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_normalized_events_dataset_id_session_ref_occurred_at"),
        "normalized_events",
        ["dataset_id", "session_ref", "occurred_at"],
        unique=False,
    )
    op.create_table(
        "profile_scopes",
        sa.Column("business_profile_id", sa.Uuid(), nullable=False),
        sa.Column("workload_arn", sa.String(length=2048), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("bucket", sa.String(length=255), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("utc_hour_start", sa.Integer(), nullable=True),
        sa.Column("utc_hour_end", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(utc_hour_start IS NULL) = (utc_hour_end IS NULL) AND utc_hour_start BETWEEN 0 AND 23 AND utc_hour_end BETWEEN 1 AND 24",
            name=op.f("ck_profile_scopes_utc_hours"),
        ),
        sa.ForeignKeyConstraint(
            ["business_profile_id"],
            ["business_profiles.id"],
            name=op.f("fk_profile_scopes_business_profile_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_scopes")),
    )
    op.create_index(
        op.f("ix_profile_scopes_business_profile_id"),
        "profile_scopes",
        ["business_profile_id"],
        unique=False,
    )
    op.create_table(
        "detection_signals",
        sa.Column("normalized_event_id", sa.Uuid(), nullable=False),
        sa.Column("business_profile_id", sa.Uuid(), nullable=True),
        sa.Column("behavioral_profile_id", sa.Uuid(), nullable=True),
        sa.Column("rule_id", sa.String(length=32), nullable=False),
        sa.Column("rule_version", sa.String(length=32), nullable=False),
        sa.Column("input_revision", sa.Integer(), nullable=False),
        sa.Column(
            "result",
            sa.Enum(
                "match",
                "no_match",
                "insufficient_evidence",
                "unknown",
                name="result",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "jsonb_typeof(reasons) = 'array'", name=op.f("ck_detection_signals_reasons_is_array")
        ),
        sa.CheckConstraint(
            "result = 'no_match' OR reasons <> '[]'::jsonb",
            name=op.f("ck_detection_signals_reasons_required"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "behavioral_profile_id"],
            ["behavioral_profiles.dataset_id", "behavioral_profiles.id"],
            name=op.f("fk_detection_signals_dataset_id_behavioral_profile_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "business_profile_id"],
            ["business_profiles.dataset_id", "business_profiles.id"],
            name=op.f("fk_detection_signals_dataset_id_business_profile_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "normalized_event_id"],
            ["normalized_events.dataset_id", "normalized_events.id"],
            name=op.f("fk_detection_signals_dataset_id_normalized_event_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_detection_signals_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_detection_signals")),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_detection_signals_dataset_id_id")),
        sa.UniqueConstraint(
            "normalized_event_id",
            "rule_id",
            "rule_version",
            "input_revision",
            name="uq_detection_signals_evaluation",
        ),
    )
    op.create_table(
        "alert_signals",
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("signal_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id", "alert_id"],
            ["alerts.dataset_id", "alerts.id"],
            name=op.f("fk_alert_signals_dataset_id_alert_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "signal_id"],
            ["detection_signals.dataset_id", "detection_signals.id"],
            name=op.f("fk_alert_signals_dataset_id_signal_id"),
        ),
        sa.PrimaryKeyConstraint("alert_id", "signal_id", name=op.f("pk_alert_signals")),
    )


def downgrade() -> None:
    op.drop_table("alert_signals")
    op.drop_table("detection_signals")
    op.drop_index(op.f("ix_profile_scopes_business_profile_id"), table_name="profile_scopes")
    op.drop_table("profile_scopes")
    op.drop_index(
        op.f("ix_normalized_events_dataset_id_session_ref_occurred_at"),
        table_name="normalized_events",
    )
    op.drop_index(
        op.f("ix_normalized_events_dataset_id_identity_id_occurred_at"),
        table_name="normalized_events",
    )
    op.drop_table("normalized_events")
    op.drop_index(op.f("ix_raw_events_dataset_id_occurred_at"), table_name="raw_events")
    op.drop_table("raw_events")
    op.drop_table("iam_policy_snapshots")
    op.drop_table("business_profiles")
    op.drop_table("behavioral_profiles")
    op.drop_index(op.f("ix_alerts_dataset_id_status_last_event_at"), table_name="alerts")
    op.drop_table("alerts")
    op.drop_table("workloads")
    op.drop_table("identities")
    op.drop_table("collection_jobs")
    op.drop_table("datasets")
