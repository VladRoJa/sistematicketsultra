"""add support chat classification suggestion and status

Revision ID: supchatcat2812
Revises: supchat281226
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchatcat2812"
down_revision = "supchat281226"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "support_conversations",
        sa.Column("suggested_classification_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "support_conversations",
        sa.Column(
            "classification_status", sa.String(length=12),
            server_default="PENDING", nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_support_conversations_suggested_classification",
        "support_conversations", "catalogo_clasificacion",
        ["suggested_classification_id"], ["id"], ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_support_conversations_classification_status", "support_conversations",
        "classification_status IN ('PENDING', 'SUGGESTED', 'CONFIRMED', 'NOT_SUPPORT')",
    )
    # Lo que ya se cerró con categoría elegida por Sistemas queda confirmado.
    op.execute(
        "UPDATE support_conversations SET classification_status = 'CONFIRMED' "
        "FROM tickets WHERE tickets.id = support_conversations.ticket_id "
        "AND tickets.clasificacion_id IS NOT NULL"
    )


def downgrade():
    op.drop_constraint(
        "ck_support_conversations_classification_status", "support_conversations", type_="check",
    )
    op.drop_constraint(
        "fk_support_conversations_suggested_classification", "support_conversations",
        type_="foreignkey",
    )
    op.drop_column("support_conversations", "classification_status")
    op.drop_column("support_conversations", "suggested_classification_id")
