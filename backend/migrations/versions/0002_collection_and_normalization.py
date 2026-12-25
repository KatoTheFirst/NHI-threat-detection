"""collection and normalization

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collection_checkpoints",
        sa.Column("bucket", sa.String(length=255), nullable=False),
        sa.Column("prefix", sa.String(length=1024), nullable=False),
        sa.Column("resume_date", sa.Date(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_collection_checkpoints_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collection_checkpoints")),
        sa.UniqueConstraint(
            "dataset_id",
            "bucket",
            "prefix",
            name=op.f("uq_collection_checkpoints_dataset_id_bucket_prefix"),
        ),
    )
    op.create_table(
        "collected_objects",
        sa.Column("collection_job_id", sa.Uuid(), nullable=False),
        sa.Column("bucket", sa.String(length=255), nullable=False),
        sa.Column("object_key", sa.String(length=1024), nullable=False),
        sa.Column("etag", sa.String(length=128), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "processed",
                "rejected",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=64), nullable=True),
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
            name=op.f("fk_collected_objects_dataset_id_collection_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_collected_objects_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collected_objects")),
        sa.UniqueConstraint(
            "dataset_id",
            "bucket",
            "object_key",
            "etag",
            name=op.f("uq_collected_objects_dataset_id_bucket_object_key_etag"),
        ),
    )
    op.create_table(
        "instance_profile_snapshots",
        sa.Column("collection_job_id", sa.Uuid(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("arn", sa.String(length=2048), nullable=False),
        sa.Column("aws_unique_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("identity_id", sa.Uuid(), nullable=True),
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
            name=op.f("fk_instance_profile_snapshots_dataset_id_collection_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_instance_profile_snapshots_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_instance_profile_snapshots_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_instance_profile_snapshots")),
        sa.UniqueConstraint(
            "collection_job_id",
            "arn",
            name=op.f("uq_instance_profile_snapshots_collection_job_id_arn"),
        ),
    )
    op.create_table(
        "sts_sessions",
        sa.Column("session_ref", sa.String(length=128), nullable=False),
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("session_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("candidate_instance_id", sa.String(length=32), nullable=True),
        sa.Column("issued_to_workload_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint(
            "last_event_at >= first_event_at", name=op.f("ck_sts_sessions_event_range")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_sts_sessions_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "issued_to_workload_id"],
            ["workloads.dataset_id", "workloads.id"],
            name=op.f("fk_sts_sessions_dataset_id_issued_to_workload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_sts_sessions_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sts_sessions")),
        sa.UniqueConstraint(
            "dataset_id", "session_ref", name=op.f("uq_sts_sessions_dataset_id_session_ref")
        ),
    )
    op.create_table(
        "workload_snapshots",
        sa.Column("collection_job_id", sa.Uuid(), nullable=False),
        sa.Column("workload_id", sa.Uuid(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("region", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=True),
        sa.Column("vpc_id", sa.String(length=64), nullable=True),
        sa.Column("subnet_id", sa.String(length=64), nullable=True),
        sa.Column("ip_addresses", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("instance_profile_arn", sa.String(length=2048), nullable=True),
        sa.Column("instance_profile_unique_id", sa.String(length=128), nullable=True),
        sa.Column("identity_id", sa.Uuid(), nullable=True),
        sa.Column("role_link", sa.String(length=32), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(role_link = 'observed') = (identity_id IS NOT NULL)",
            name=op.f("ck_workload_snapshots_role_link_matches"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "collection_job_id"],
            ["collection_jobs.dataset_id", "collection_jobs.id"],
            name=op.f("fk_workload_snapshots_dataset_id_collection_job_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_workload_snapshots_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "workload_id"],
            ["workloads.dataset_id", "workloads.id"],
            name=op.f("fk_workload_snapshots_dataset_id_workload_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_workload_snapshots_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workload_snapshots")),
        sa.UniqueConstraint(
            "collection_job_id",
            "workload_id",
            name=op.f("uq_workload_snapshots_collection_job_id_workload_id"),
        ),
    )
    op.create_index(
        op.f("ix_workload_snapshots_dataset_id_identity_id_observed_at"),
        "workload_snapshots",
        ["dataset_id", "identity_id", "observed_at"],
        unique=False,
    )
    op.add_column(
        "collection_jobs",
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.alter_column(
        "iam_policy_snapshots",
        "document",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
    )
    op.alter_column(
        "iam_policy_snapshots",
        "document_sha256",
        existing_type=sa.VARCHAR(length=64),
        nullable=True,
    )
    op.drop_constraint(
        op.f("uq_iam_policy_snapshots_observation"), "iam_policy_snapshots", type_="unique"
    )
    op.create_unique_constraint(
        "uq_iam_policy_snapshots_observation",
        "iam_policy_snapshots",
        ["dataset_id", "identity_id", "policy_type", "policy_name", "policy_arn", "observed_at"],
        postgresql_nulls_not_distinct=True,
    )
    op.add_column(
        "normalized_events", sa.Column("event_category", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "normalized_events", sa.Column("user_identity_type", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "normalized_events", sa.Column("principal_arn", sa.String(length=2048), nullable=True)
    )
    op.add_column(
        "normalized_events", sa.Column("source_ip_address", sa.String(length=255), nullable=True)
    )
    op.add_column("normalized_events", sa.Column("user_agent", sa.Text(), nullable=True))
    op.add_column(
        "normalized_events", sa.Column("vpc_endpoint_id", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "normalized_events",
        sa.Column(
            "action_status",
            sa.Enum(
                "mapped",
                "unsupported",
                name="action_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="unsupported",
            nullable=False,
        ),
    )
    op.add_column(
        "normalized_events",
        sa.Column(
            "iam_actions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "normalized_events", sa.Column("resource_type", sa.String(length=64), nullable=True)
    )
    op.add_column("normalized_events", sa.Column("resource_name", sa.Text(), nullable=True))
    op.add_column("normalized_events", sa.Column("resource_arn", sa.Text(), nullable=True))
    op.add_column(
        "normalized_events",
        sa.Column(
            "unknown_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.alter_column(
        "normalized_events", "event_source", existing_type=sa.VARCHAR(length=128), nullable=True
    )
    op.alter_column(
        "normalized_events", "event_name", existing_type=sa.VARCHAR(length=128), nullable=True
    )
    op.alter_column(
        "normalized_events",
        "error_code",
        existing_type=sa.VARCHAR(length=128),
        type_=sa.String(length=1024),
        existing_nullable=True,
    )
    op.create_foreign_key(
        op.f("fk_normalized_events_dataset_id_session_ref"),
        "normalized_events",
        "sts_sessions",
        ["dataset_id", "session_ref"],
        ["dataset_id", "session_ref"],
    )
    # Alembic không tự phát hiện CHECK.
    op.create_check_constraint(
        op.f("ck_iam_policy_snapshots_document_with_digest"),
        "iam_policy_snapshots",
        "(document IS NULL) = (document_sha256 IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_iam_policy_snapshots_document_with_digest"), "iam_policy_snapshots", type_="check"
    )
    op.drop_constraint(
        op.f("fk_normalized_events_dataset_id_session_ref"), "normalized_events", type_="foreignkey"
    )
    op.alter_column(
        "normalized_events",
        "error_code",
        existing_type=sa.String(length=1024),
        type_=sa.VARCHAR(length=128),
        existing_nullable=True,
    )
    op.alter_column(
        "normalized_events", "event_name", existing_type=sa.VARCHAR(length=128), nullable=False
    )
    op.alter_column(
        "normalized_events", "event_source", existing_type=sa.VARCHAR(length=128), nullable=False
    )
    op.drop_column("normalized_events", "unknown_fields")
    op.drop_column("normalized_events", "resource_arn")
    op.drop_column("normalized_events", "resource_name")
    op.drop_column("normalized_events", "resource_type")
    op.drop_column("normalized_events", "iam_actions")
    op.drop_column("normalized_events", "action_status")
    op.drop_column("normalized_events", "vpc_endpoint_id")
    op.drop_column("normalized_events", "user_agent")
    op.drop_column("normalized_events", "source_ip_address")
    op.drop_column("normalized_events", "principal_arn")
    op.drop_column("normalized_events", "user_identity_type")
    op.drop_column("normalized_events", "event_category")
    op.drop_constraint(
        "uq_iam_policy_snapshots_observation", "iam_policy_snapshots", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_iam_policy_snapshots_observation"),
        "iam_policy_snapshots",
        ["dataset_id", "identity_id", "policy_type", "policy_name", "observed_at"],
        postgresql_nulls_not_distinct=False,
    )
    op.alter_column(
        "iam_policy_snapshots",
        "document_sha256",
        existing_type=sa.VARCHAR(length=64),
        nullable=False,
    )
    op.alter_column(
        "iam_policy_snapshots",
        "document",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
    )
    op.drop_column("collection_jobs", "details")
    op.drop_index(
        op.f("ix_workload_snapshots_dataset_id_identity_id_observed_at"),
        table_name="workload_snapshots",
    )
    op.drop_table("workload_snapshots")
    op.drop_table("sts_sessions")
    op.drop_table("instance_profile_snapshots")
    op.drop_table("collected_objects")
    op.drop_table("collection_checkpoints")
