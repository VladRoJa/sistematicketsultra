"""Durable weekly churn contact reservation.

Revision ID: churnseq113026
Revises: svchurn113026
"""
from alembic import op
import sqlalchemy as sa

revision = "churnseq113026"
down_revision = "svchurn113026"
branch_labels = None
depends_on = None

TABLE = "marketing_churn_contacts"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("episode_id", sa.BigInteger(), sa.ForeignKey("socios_vencidos_cartera.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("member_id", sa.String(64), nullable=False),
        sa.Column("branch_key", sa.String(255), nullable=False),
        sa.Column("segment", sa.String(1), nullable=False),
        sa.Column("stage", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="RESERVED"),
        sa.Column("campaign_id", sa.BigInteger(), sa.ForeignKey("marketing_campaign_v2_campaigns.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("recipient_id", sa.BigInteger(), sa.ForeignKey("marketing_campaign_v2_recipients.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.UniqueConstraint("business_date", "member_id", name="uq_churn_contact_day_member"),
        sa.UniqueConstraint("recipient_id", name="uq_churn_contact_recipient"),
        sa.CheckConstraint("segment IN ('A','B') AND stage BETWEEN 1 AND 4", name="ck_churn_contact_stage"),
        sa.CheckConstraint("status IN ('RESERVED','LINKED','SUBMITTED','NOT_SENT','REVIEW_REQUIRED')", name="ck_churn_contact_status"),
        sa.CheckConstraint("EXTRACT(ISODOW FROM business_date) = 1", name="ck_churn_contact_monday"),
        sa.CheckConstraint("status <> 'SUBMITTED' OR (campaign_id IS NOT NULL AND recipient_id IS NOT NULL)", name="ck_churn_contact_submitted_link"),
    )
    op.create_index("ix_churn_contact_member_history", TABLE, ["member_id", "business_date"])
    op.create_index("ix_churn_contact_episode_segment", TABLE, ["episode_id", "segment"])


def downgrade():
    op.drop_table(TABLE)
