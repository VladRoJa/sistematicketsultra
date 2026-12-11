"""Preserve template inventory observations, not historical billing claims."""
from alembic import op
import sqlalchemy as sa

revision = "ivinv121126"
down_revision = "ivcost121126"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "marketing_iventas_inventory_snapshots",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_jsonl", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("marketing_iventas_inventory_snapshots")
