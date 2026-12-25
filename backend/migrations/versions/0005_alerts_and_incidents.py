"""alerts and incidents

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("identity_id", sa.Uuid(), nullable=False),
        sa.Column("group_key", sa.String(length=256), nullable=False),
        sa.Column("session_ref", sa.String(length=128), nullable=True),
        sa.Column(
            "classification",
            sa.Enum(
                "suspected_nhi_abuse",
                "business_scope_violation",
                "attempted_scope_violation",
                "context_mismatch",
                "behavioral_anomaly",
                "configuration_exposure",
                "insufficient_evidence",
                name="classification",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "priority",
            sa.Enum(
                "critical",
                "high",
                "medium",
                "low",
                "info",
                name="priority",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("alert_count", sa.Integer(), nullable=False),
        sa.Column("first_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "last_event_at >= first_event_at", name=op.f("ck_incidents_event_range")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "identity_id"],
            ["identities.dataset_id", "identities.id"],
            name=op.f("fk_incidents_dataset_id_identity_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_incidents_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
        sa.UniqueConstraint(
            "dataset_id", "group_key", name=op.f("uq_incidents_dataset_id_group_key")
        ),
        sa.UniqueConstraint("dataset_id", "id", name=op.f("uq_incidents_dataset_id_id")),
    )
    op.create_index(
        op.f("ix_incidents_dataset_id_last_event_at"),
        "incidents",
        ["dataset_id", "last_event_at"],
        unique=False,
    )
    op.create_table(
        "alert_events",
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("normalized_event_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dataset_id", "alert_id"],
            ["alerts.dataset_id", "alerts.id"],
            name=op.f("fk_alert_events_dataset_id_alert_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "normalized_event_id"],
            ["normalized_events.dataset_id", "normalized_events.id"],
            name=op.f("fk_alert_events_dataset_id_normalized_event_id"),
        ),
        sa.PrimaryKeyConstraint("alert_id", "normalized_event_id", name=op.f("pk_alert_events")),
    )
    op.create_table(
        "alert_history",
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("actor_ref", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id", "alert_id"],
            ["alerts.dataset_id", "alerts.id"],
            name=op.f("fk_alert_history_dataset_id_alert_id"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name=op.f("fk_alert_history_dataset_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_history")),
    )
    op.create_index(
        op.f("ix_alert_history_alert_id_revision"),
        "alert_history",
        ["alert_id", "revision"],
        unique=False,
    )
    op.add_column("alerts", sa.Column("incident_id", sa.Uuid(), nullable=True))
    op.add_column(
        "alerts",
        sa.Column(
            "classification",
            sa.Enum(
                "suspected_nhi_abuse",
                "business_scope_violation",
                "attempted_scope_violation",
                "context_mismatch",
                "behavioral_anomaly",
                "configuration_exposure",
                "insufficient_evidence",
                name="classification",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "alerts",
        sa.Column(
            "priority",
            sa.Enum(
                "critical",
                "high",
                "medium",
                "low",
                "info",
                name="priority",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "alerts",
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
        "alerts",
        sa.Column(
            "resolution",
            sa.Enum(
                "confirmed_abuse",
                "legitimate",
                "configuration_fixed",
                "inconclusive",
                name="resolution",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
    )
    op.add_column("alerts", sa.Column("is_current", sa.Boolean(), nullable=False))
    op.add_column("alerts", sa.Column("engine_version", sa.String(length=32), nullable=False))
    op.add_column("alerts", sa.Column("content_digest", sa.String(length=64), nullable=False))
    op.add_column("alerts", sa.Column("event_count", sa.Integer(), nullable=False))
    op.add_column(
        "alerts", sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False)
    )
    op.add_column(
        "alerts", sa.Column("limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False)
    )
    op.add_column(
        "alerts",
        sa.Column("recommendations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_foreign_key(
        op.f("fk_alerts_dataset_id_incident_id"),
        "alerts",
        "incidents",
        ["dataset_id", "incident_id"],
        ["dataset_id", "id"],
    )
    # Alembic không tự phát hiện CHECK.
    op.create_check_constraint(
        op.f("ck_alerts_closed_has_resolution"),
        "alerts",
        "(status = 'closed') = (resolution IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_alerts_closed_has_resolution"), "alerts", type_="check")
    op.drop_constraint(op.f("fk_alerts_dataset_id_incident_id"), "alerts", type_="foreignkey")
    op.drop_column("alerts", "recommendations")
    op.drop_column("alerts", "limitations")
    op.drop_column("alerts", "evidence")
    op.drop_column("alerts", "event_count")
    op.drop_column("alerts", "content_digest")
    op.drop_column("alerts", "engine_version")
    op.drop_column("alerts", "is_current")
    op.drop_column("alerts", "resolution")
    op.drop_column("alerts", "confidence")
    op.drop_column("alerts", "priority")
    op.drop_column("alerts", "classification")
    op.drop_column("alerts", "incident_id")
    op.drop_index(op.f("ix_alert_history_alert_id_revision"), table_name="alert_history")
    op.drop_table("alert_history")
    op.drop_table("alert_events")
    op.drop_index(op.f("ix_incidents_dataset_id_last_event_at"), table_name="incidents")
    op.drop_table("incidents")
