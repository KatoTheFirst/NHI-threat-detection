"""behavioral baseline

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

BASELINE_CHECKS = {
    "version_positive": "version > 0",
    "approval_recorded": "status = 'draft' OR (approver_ref IS NOT NULL "
    "AND approved_at IS NOT NULL AND effective_from IS NOT NULL)",
    "effective_after_learning": "effective_from >= window_end",
    "effective_range": "effective_to >= effective_from",
}


def upgrade() -> None:
    op.add_column("behavioral_profiles", sa.Column("segment", sa.String(length=64), nullable=False))
    op.add_column("behavioral_profiles", sa.Column("workload_id", sa.Uuid(), nullable=True))
    op.add_column("behavioral_profiles", sa.Column("version", sa.Integer(), nullable=False))
    op.add_column(
        "behavioral_profiles",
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
    )
    op.add_column(
        "behavioral_profiles",
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.add_column(
        "behavioral_profiles",
        sa.Column("features", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.add_column(
        "behavioral_profiles",
        sa.Column("learning_input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.add_column(
        "behavioral_profiles",
        sa.Column("excluded", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.add_column(
        "behavioral_profiles", sa.Column("content_digest", sa.String(length=64), nullable=False)
    )
    op.add_column(
        "behavioral_profiles", sa.Column("approver_ref", sa.String(length=128), nullable=True)
    )
    op.add_column(
        "behavioral_profiles", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "behavioral_profiles",
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "behavioral_profiles", sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint(op.f("uq_behavioral_profiles_window"), "behavioral_profiles", type_="unique")
    op.create_unique_constraint(
        op.f("uq_behavioral_profiles_identity_id_segment_version"),
        "behavioral_profiles",
        ["identity_id", "segment", "version"],
    )
    op.create_foreign_key(
        op.f("fk_behavioral_profiles_dataset_id_workload_id"),
        "behavioral_profiles",
        "workloads",
        ["dataset_id", "workload_id"],
        ["dataset_id", "id"],
    )
    op.drop_column("behavioral_profiles", "counts")
    op.add_column(
        "detection_signals", sa.Column("subject_key", sa.String(length=255), nullable=True)
    )
    op.execute(
        "UPDATE detection_signals SET subject_key = CASE WHEN normalized_event_id IS NULL "
        "THEN 'identity:' || identity_id ELSE 'event:' || normalized_event_id END"
    )
    op.alter_column("detection_signals", "subject_key", nullable=False)
    op.drop_index(
        op.f("uq_detection_signals_configuration"),
        table_name="detection_signals",
        postgresql_where="(normalized_event_id IS NULL)",
    )
    op.drop_constraint(op.f("uq_detection_signals_evaluation"), "detection_signals", type_="unique")
    op.create_unique_constraint(
        "uq_detection_signals_evaluation",
        "detection_signals",
        ["dataset_id", "subject_key", "rule_id", "rule_version", "input_revision"],
    )
    # Alembic không tự phát hiện CHECK và EXCLUDE.
    for name, condition in BASELINE_CHECKS.items():
        op.create_check_constraint(
            op.f(f"ck_behavioral_profiles_{name}"), "behavioral_profiles", condition
        )
    op.execute(
        "ALTER TABLE behavioral_profiles ADD CONSTRAINT ex_behavioral_profiles_effective_period "
        "EXCLUDE USING gist (identity_id WITH =, segment WITH =, "
        "tstzrange(effective_from, effective_to) WITH &&) WHERE (status <> 'draft')"
    )
    _set_categories("'configuration', 'activity', 'context', 'behavior'")


def _set_categories(values: str) -> None:
    name = op.f("ck_detection_signals_category")
    op.drop_constraint(name, "detection_signals", type_="check")
    op.create_check_constraint(name, "detection_signals", f"category IN ({values})")


def downgrade() -> None:
    # Tín hiệu và baseline của Phase 4 không biểu diễn được trong schema cũ, có thể tạo lại.
    op.execute("DELETE FROM detection_signals WHERE category = 'behavior'")
    op.execute("DELETE FROM behavioral_profiles")
    _set_categories("'configuration', 'activity', 'context'")
    op.drop_constraint("ex_behavioral_profiles_effective_period", "behavioral_profiles")
    for name in BASELINE_CHECKS:
        op.drop_constraint(
            op.f(f"ck_behavioral_profiles_{name}"), "behavioral_profiles", type_="check"
        )
    op.drop_constraint("uq_detection_signals_evaluation", "detection_signals", type_="unique")
    op.create_unique_constraint(
        op.f("uq_detection_signals_evaluation"),
        "detection_signals",
        ["normalized_event_id", "rule_id", "rule_version", "input_revision"],
        postgresql_nulls_not_distinct=False,
    )
    op.create_index(
        op.f("uq_detection_signals_configuration"),
        "detection_signals",
        ["identity_id", "rule_id", "rule_version", "input_revision"],
        unique=True,
        postgresql_where="(normalized_event_id IS NULL)",
    )
    op.drop_column("detection_signals", "subject_key")
    op.add_column(
        "behavioral_profiles",
        sa.Column(
            "counts", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False
        ),
    )
    op.drop_constraint(
        op.f("fk_behavioral_profiles_dataset_id_workload_id"),
        "behavioral_profiles",
        type_="foreignkey",
    )
    op.drop_constraint(
        op.f("uq_behavioral_profiles_identity_id_segment_version"),
        "behavioral_profiles",
        type_="unique",
    )
    op.create_unique_constraint(
        op.f("uq_behavioral_profiles_window"),
        "behavioral_profiles",
        ["identity_id", "model_version", "window_start", "window_end"],
        postgresql_nulls_not_distinct=False,
    )
    op.drop_column("behavioral_profiles", "effective_to")
    op.drop_column("behavioral_profiles", "effective_from")
    op.drop_column("behavioral_profiles", "approved_at")
    op.drop_column("behavioral_profiles", "approver_ref")
    op.drop_column("behavioral_profiles", "content_digest")
    op.drop_column("behavioral_profiles", "excluded")
    op.drop_column("behavioral_profiles", "learning_input")
    op.drop_column("behavioral_profiles", "features")
    op.drop_column("behavioral_profiles", "params")
    op.drop_column("behavioral_profiles", "status")
    op.drop_column("behavioral_profiles", "version")
    op.drop_column("behavioral_profiles", "workload_id")
    op.drop_column("behavioral_profiles", "segment")
