"""add support chat conversations and messages

Revision ID: supchat281226
Revises: pausecap121426
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchat281226"
down_revision = "pausecap121426"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "support_conversations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("ticket_id", sa.Integer(), nullable=False),
        sa.Column("sucursal_id", sa.Integer(), nullable=False),
        sa.Column("opened_by_user_id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("subject", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_support_reply_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_requested_side", sa.String(length=10), nullable=True),
        sa.Column("close_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_result", sa.String(length=12), nullable=True),
        sa.Column("unconfirmed_side", sa.String(length=10), nullable=True),
        sa.CheckConstraint(
            "close_requested_side IS NULL OR close_requested_side IN ('BRANCH', 'SUPPORT')",
            name="ck_support_conversations_requested_side",
        ),
        sa.CheckConstraint(
            "unconfirmed_side IS NULL OR unconfirmed_side IN ('BRANCH', 'SUPPORT')",
            name="ck_support_conversations_unconfirmed_side",
        ),
        sa.CheckConstraint(
            "close_result IS NULL OR close_result IN ('CONFIRMED', 'AUTO')",
            name="ck_support_conversations_close_result",
        ),
        sa.CheckConstraint(
            "(close_requested_side IS NULL) = (close_deadline_at IS NULL) "
            "AND (close_requested_side IS NULL) = (close_requested_at IS NULL)",
            name="ck_support_conversations_close_request_complete",
        ),
        sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["sucursal_id"], ["sucursales.sucursal_id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["opened_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ticket_id"),
        sa.UniqueConstraint(
            "opened_by_user_id", "client_id", name="uq_support_conversations_client",
        ),
    )
    op.create_index(
        "ix_support_conversations_branch_activity", "support_conversations",
        ["sucursal_id", "last_activity_at"],
    )
    op.create_index(
        "ix_support_conversations_deadline", "support_conversations", ["close_deadline_at"],
    )
    op.create_table(
        "support_messages",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=True),
        sa.Column("author_user_id", sa.Integer(), nullable=True),
        sa.Column("author_label", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('USER', 'SYSTEM')", name="ck_support_messages_kind"),
        sa.CheckConstraint(
            "kind = 'SYSTEM' OR (side IN ('BRANCH', 'SUPPORT') "
            "AND author_user_id IS NOT NULL AND author_label IS NOT NULL)",
            name="ck_support_messages_user_author",
        ),
        sa.CheckConstraint("length(trim(body)) > 0", name="ck_support_messages_body"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["support_conversations.id"], ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["author_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id", "client_id", name="uq_support_messages_client",
        ),
    )
    op.create_index(
        "ix_support_messages_conversation_id_id", "support_messages",
        ["conversation_id", "id"],
    )


def downgrade():
    op.drop_table("support_messages")
    op.drop_table("support_conversations")
