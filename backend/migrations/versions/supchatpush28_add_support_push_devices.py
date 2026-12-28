"""add support chat push devices and unattended alert

Revision ID: supchatpush28
Revises: supchatread28
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchatpush28"
down_revision = "supchatread28"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "support_push_devices",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("p256dh", sa.String(length=120), nullable=False),
        sa.Column("auth", sa.String(length=40), nullable=False),
        sa.Column("last_message_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint", name="uq_support_push_devices_endpoint"),
    )
    op.create_index("ix_support_push_devices_user_id", "support_push_devices", ["user_id"])
    op.add_column(
        "support_conversations",
        sa.Column("unattended_alert_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("support_conversations", "unattended_alert_at")
    op.drop_table("support_push_devices")
