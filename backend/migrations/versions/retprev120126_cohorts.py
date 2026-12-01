"""Persist prevention PREVIEW cohorts without outbound reservations."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "retprev120126"
down_revision = "svid113026episode"
branch_labels = None
depends_on = None


def upgrade():
    document = sa.JSON().with_variant(JSONB(), "postgresql")
    op.create_table(
        "marketing_retention_preview_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("cutoff_date", sa.Date(), nullable=False, unique=True),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("evidence", document, nullable=False),
        sa.Column("followups", document, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_table(
        "marketing_retention_preview_members",
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("marketing_retention_preview_runs.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("member_id", sa.String(64), primary_key=True),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("visit_count", sa.Integer(), nullable=False),
        sa.Column("last_visit_date", sa.Date(), nullable=False),
        sa.Column("exclusion", sa.String(48), nullable=True),
        sa.Column("followups", document, nullable=False),
        sa.CheckConstraint("visit_count BETWEEN 1 AND 3", name="ck_retention_preview_visits"),
    )
    op.create_index("ix_retention_preview_member_history", "marketing_retention_preview_members", ["member_id"])


def downgrade():
    op.drop_table("marketing_retention_preview_members")
    op.drop_table("marketing_retention_preview_runs")
