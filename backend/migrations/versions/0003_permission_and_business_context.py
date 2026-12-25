"""permission and business context

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SIGNAL_CHECKS = {
    "has_subject": "normalized_event_id IS NOT NULL OR identity_id IS NOT NULL",
    "configuration_has_no_event": "category <> 'configuration' OR normalized_event_id IS NULL",
    "activity_has_event": "category <> 'activity' OR normalized_event_id IS NOT NULL",
}


def upgrade() -> None:
    op.add_column(
        "business_profiles",
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "origin",
            sa.Enum(
                "declared",
                "suggested",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="declared",
            nullable=False,
        ),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "suggestion_basis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "expected_workloads",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "approved_cidrs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "approved_vpc_endpoints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "business_profiles",
        sa.Column(
            "expected_user_agents",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("detection_signals", sa.Column("identity_id", sa.Uuid(), nullable=True))
    op.add_column(
        "detection_signals",
        sa.Column(
            "category",
            sa.Enum(
                "configuration",
                "activity",
                "context",
                name="category",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "detection_signals", sa.Column("content_digest", sa.String(length=64), nullable=False)
    )
    op.add_column(
        "detection_signals",
        sa.Column(
            "confidence",
            sa.Enum(
                "high",
                "medium",
                "low",
                name="confidence",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "detection_signals",
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "detection_signals",
        sa.Column(
            "limitations",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.alter_column(
        "detection_signals", "normalized_event_id", existing_type=sa.UUID(), nullable=True
    )
    op.alter_column(
        "detection_signals",
        "rule_id",
        existing_type=sa.VARCHAR(length=32),
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    op.create_index(
        "uq_detection_signals_configuration",
        "detection_signals",
        ["identity_id", "rule_id", "rule_version", "input_revision"],
        unique=True,
        postgresql_where=sa.text("normalized_event_id IS NULL"),
    )
    op.create_foreign_key(
        op.f("fk_detection_signals_dataset_id_identity_id"),
        "detection_signals",
        "identities",
        ["dataset_id", "identity_id"],
        ["dataset_id", "id"],
    )
    op.add_column(
        "profile_scopes",
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    # Alembic không tự phát hiện CHECK và EXCLUDE.
    op.drop_constraint(op.f("ck_business_profiles_valid_range"), "business_profiles", type_="check")
    op.create_check_constraint(
        op.f("ck_business_profiles_valid_range"), "business_profiles", "valid_to >= valid_from"
    )
    op.create_check_constraint(
        op.f("ck_business_profiles_revision_positive"), "business_profiles", "revision > 0"
    )
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(
        "ALTER TABLE business_profiles ADD CONSTRAINT ex_business_profiles_effective_period "
        "EXCLUDE USING gist (identity_id WITH =, tstzrange(valid_from, valid_to) WITH &&) "
        "WHERE (status <> 'draft')"
    )
    for name, condition in SIGNAL_CHECKS.items():
        op.create_check_constraint(
            op.f(f"ck_detection_signals_{name}"), "detection_signals", condition
        )


def downgrade() -> None:
    for name in SIGNAL_CHECKS:
        op.drop_constraint(op.f(f"ck_detection_signals_{name}"), "detection_signals", type_="check")
    # Giữ extension btree_gist vì có thể được dùng ở nơi khác.
    op.drop_constraint("ex_business_profiles_effective_period", "business_profiles")
    op.drop_constraint(
        op.f("ck_business_profiles_revision_positive"), "business_profiles", type_="check"
    )
    op.drop_constraint(op.f("ck_business_profiles_valid_range"), "business_profiles", type_="check")
    op.create_check_constraint(
        op.f("ck_business_profiles_valid_range"), "business_profiles", "valid_to > valid_from"
    )
    op.drop_column("profile_scopes", "position")
    op.drop_constraint(
        op.f("fk_detection_signals_dataset_id_identity_id"), "detection_signals", type_="foreignkey"
    )
    op.drop_index(
        "uq_detection_signals_configuration",
        table_name="detection_signals",
        postgresql_where=sa.text("normalized_event_id IS NULL"),
    )
    op.alter_column(
        "detection_signals",
        "rule_id",
        existing_type=sa.String(length=64),
        type_=sa.VARCHAR(length=32),
        existing_nullable=False,
    )
    op.alter_column(
        "detection_signals", "normalized_event_id", existing_type=sa.UUID(), nullable=False
    )
    op.drop_column("detection_signals", "limitations")
    op.drop_column("detection_signals", "evidence")
    op.drop_column("detection_signals", "confidence")
    op.drop_column("detection_signals", "content_digest")
    op.drop_column("detection_signals", "category")
    op.drop_column("detection_signals", "identity_id")
    op.drop_column("business_profiles", "expected_user_agents")
    op.drop_column("business_profiles", "approved_vpc_endpoints")
    op.drop_column("business_profiles", "approved_cidrs")
    op.drop_column("business_profiles", "expected_workloads")
    op.drop_column("business_profiles", "suggestion_basis")
    op.drop_column("business_profiles", "origin")
    op.drop_column("business_profiles", "revision")
