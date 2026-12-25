"""system settings

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_settings",
        sa.Column("collection_mode", sa.String(length=16), nullable=False),
        sa.Column("baseline", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "collection_mode IN ('offline', 'aws')", name=op.f("ck_system_settings_collection_mode")
        ),
        sa.CheckConstraint(
            "id = '00000000-0000-0000-0000-000000000001'", name=op.f("ck_system_settings_singleton")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_system_settings")),
    )
    # Mode aws giữ nguyên hành vi cũ: chỉ có tác dụng khi .env đã bật thu thập.
    op.execute(
        "INSERT INTO system_settings (id, collection_mode, baseline, revision) "
        "VALUES ('00000000-0000-0000-0000-000000000001', 'aws', '{}', 1)"
    )


def downgrade() -> None:
    op.drop_table("system_settings")
