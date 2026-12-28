"""support chat keeps its own state; ticket is created when it is a support

Revision ID: supchatstate28
Revises: supchatpush28
Create Date: 2026-12-28
"""

from alembic import op
import sqlalchemy as sa


revision = "supchatstate28"
down_revision = "supchatpush28"
branch_labels = None
depends_on = None

TABLE = "support_conversations"


def upgrade():
    op.add_column(TABLE, sa.Column(
        "state", sa.String(length=15), server_default="NEW", nullable=False,
    ))
    op.add_column(TABLE, sa.Column("assigned_user_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("work_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("resolution_note", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("classification_id", sa.Integer(), nullable=True))
    op.add_column(TABLE, sa.Column("not_support_reason", sa.String(length=12), nullable=True))
    op.create_foreign_key(
        "fk_support_conversations_assigned_user", TABLE, "users",
        ["assigned_user_id"], ["id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_support_conversations_classification", TABLE, "catalogo_clasificacion",
        ["classification_id"], ["id"], ondelete="SET NULL",
    )
    # Hasta ahora el estado vivía en el ticket.
    op.execute("""
        UPDATE support_conversations AS c
        SET state = CASE
                WHEN t.estado = 'finalizado' THEN 'CLOSED'
                WHEN t.estado = 'por_validar' AND c.close_requested_side IS NOT NULL
                    THEN 'PENDING_CLOSE'
                WHEN t.estado = 'abierto' THEN 'NEW'
                ELSE 'IN_PROGRESS'
            END,
            assigned_user_id = (SELECT u.id FROM users u WHERE u.username = t.asignado_a),
            work_started_at = t.fecha_en_progreso,
            resolved_at = t.fecha_finalizado,
            resolution_note = t.notas_cierre,
            classification_id = t.clasificacion_id,
            not_support_reason = CASE
                WHEN c.classification_status = 'NOT_SUPPORT' THEN 'OTHER_AREA'
            END
        FROM tickets t
        WHERE t.id = c.ticket_id
    """)
    op.create_check_constraint(
        "ck_support_conversations_state", TABLE,
        "state IN ('NEW', 'IN_PROGRESS', 'PENDING_CLOSE', 'CLOSED')",
    )
    op.create_check_constraint(
        "ck_support_conversations_not_support_reason", TABLE,
        "(classification_status = 'NOT_SUPPORT') = (not_support_reason IS NOT NULL) "
        "AND (not_support_reason IS NULL OR not_support_reason IN ('QUERY', 'OTHER_AREA'))",
    )
    op.drop_constraint("ck_support_conversations_close_result", TABLE, type_="check")
    op.create_check_constraint(
        "ck_support_conversations_close_result", TABLE,
        "close_result IS NULL OR close_result IN ('CONFIRMED', 'AUTO', 'DIRECT')",
    )
    op.alter_column(TABLE, "ticket_id", existing_type=sa.Integer(), nullable=True)


def downgrade():
    # Falla a propósito si ya hay conversaciones sin ticket: no se borran ni se inventan.
    op.alter_column(TABLE, "ticket_id", existing_type=sa.Integer(), nullable=False)
    op.drop_constraint("ck_support_conversations_close_result", TABLE, type_="check")
    op.create_check_constraint(
        "ck_support_conversations_close_result", TABLE,
        "close_result IS NULL OR close_result IN ('CONFIRMED', 'AUTO')",
    )
    op.drop_constraint("ck_support_conversations_not_support_reason", TABLE, type_="check")
    op.drop_constraint("ck_support_conversations_state", TABLE, type_="check")
    op.drop_constraint("fk_support_conversations_classification", TABLE, type_="foreignkey")
    op.drop_constraint("fk_support_conversations_assigned_user", TABLE, type_="foreignkey")
    for column in (
        "not_support_reason", "classification_id", "resolution_note", "resolved_at",
        "work_started_at", "assigned_user_id", "state",
    ):
        op.drop_column(TABLE, column)
