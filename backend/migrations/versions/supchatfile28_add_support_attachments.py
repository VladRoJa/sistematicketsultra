"""add support chat photos and videos

Revision ID: supchatfile28
Revises: supchatstate28
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchatfile28"
down_revision = "supchatstate28"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "support_attachments",
        sa.Column("message_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("kind", sa.String(length=5), nullable=False),
        sa.Column("storage_key", sa.String(length=60), nullable=False),
        sa.Column("mime_type", sa.String(length=30), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('IMAGE', 'VIDEO')", name="ck_support_attachments_kind"),
        sa.ForeignKeyConstraint(["message_id"], ["support_messages.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("message_id"),
        sa.UniqueConstraint("storage_key", name="uq_support_attachments_storage_key"),
    )


def downgrade():
    op.drop_table("support_attachments")
