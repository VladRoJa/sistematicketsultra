"""add support chat read marks

Revision ID: supchatread28
Revises: supchatcat2812
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchatread28"
down_revision = "supchatcat2812"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "support_read_marks",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("last_read_message_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["support_conversations.id"], ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "conversation_id"),
    )


def downgrade():
    op.drop_table("support_read_marks")
