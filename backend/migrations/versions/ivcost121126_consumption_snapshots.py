"""Store raw iVentas cost API observations, without overwriting history."""
from alembic import op
import sqlalchemy as sa

revision = "ivcost121126"
down_revision = "sysstock121026"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "marketing_iventas_cost_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("data_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_json", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("period_to >= period_from AND period_to - period_from <= 30",
                           name="ck_iventas_cost_period"),
    )
    op.create_index("ix_iventas_cost_period_asof", "marketing_iventas_cost_snapshots",
                    ["period_from", "period_to", "data_as_of", "id"])


def downgrade():
    op.drop_index("ix_iventas_cost_period_asof", table_name="marketing_iventas_cost_snapshots")
    op.drop_table("marketing_iventas_cost_snapshots")
