"""Reference FIX observations for iVentas BI."""
from alembic import op
import sqlalchemy as sa

revision = "ivfx121126"
down_revision = "ivinv121126"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("marketing_iventas_fix_snapshots",
        sa.Column("id",sa.BigInteger(),primary_key=True,autoincrement=True),
        sa.Column("month_start",sa.Date(),nullable=False),
        sa.Column("through_date",sa.Date(),nullable=False),
        sa.Column("observed_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("raw_json",sa.Text(),nullable=False),
        sa.Column("sha256",sa.String(64),nullable=False),
        sa.UniqueConstraint("month_start","through_date","sha256",name="uq_iventas_fix_capture"),
        sa.CheckConstraint("through_date >= month_start AND through_date - month_start <= 30",
                           name="ck_iventas_fix_period"))
    op.create_index("ix_iventas_fix_period","marketing_iventas_fix_snapshots",
                    ["month_start","through_date","observed_at","id"])


def downgrade():
    op.drop_table("marketing_iventas_fix_snapshots")
