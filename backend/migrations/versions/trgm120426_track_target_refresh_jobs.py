"""Enqueue monthly target republishing without running Gasca.

Revision ID: trgm120426
Revises: chpilot120326
"""
from alembic import op
import sqlalchemy as sa

revision = "trgm120426"
down_revision = "chpilot120326"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "track_monthly_targets_refresh_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("target_month", sa.Date(), nullable=False),
        sa.Column("desired_generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("processing_generation", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.UniqueConstraint("target_month", name="uq_track_targets_refresh_month"),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="ck_track_targets_refresh_status",
        ),
        sa.CheckConstraint(
            "EXTRACT(DAY FROM target_month) = 1",
            name="ck_track_targets_refresh_month",
        ),
    )
    op.create_index(
        "ix_track_targets_refresh_claim",
        "track_monthly_targets_refresh_jobs",
        ["status", "next_retry_at", "requested_at"],
    )


def downgrade():
    bind = op.get_bind()
    has_jobs = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM track_monthly_targets_refresh_jobs)")
    ).scalar()
    if has_jobs:
        raise RuntimeError(
            "No se elimina una cola de republicación de metas con historial."
        )
    op.drop_index("ix_track_targets_refresh_claim", table_name="track_monthly_targets_refresh_jobs")
    op.drop_table("track_monthly_targets_refresh_jobs")
