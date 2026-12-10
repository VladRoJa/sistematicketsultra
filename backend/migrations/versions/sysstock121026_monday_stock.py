"""Monday system checklist stock.

Revision ID: sysstock121026
Revises: eqhist120926
"""
from alembic import op
import sqlalchemy as sa

revision = "sysstock121026"
down_revision = "eqhist120926"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("system_daily_checks", sa.Column("fingerprint_reader_stock", sa.Integer(), nullable=True))
    op.add_column("system_daily_checks", sa.Column("keyboard_rubber_stock", sa.Integer(), nullable=True))
    op.add_column("system_daily_checks", sa.Column("stock_alert_status", sa.String(16), nullable=True))
    op.create_check_constraint(
        "ck_system_daily_checks_stock_pair", "system_daily_checks",
        "(fingerprint_reader_stock IS NULL AND keyboard_rubber_stock IS NULL) OR "
        "(fingerprint_reader_stock IS NOT NULL AND keyboard_rubber_stock IS NOT NULL "
        "AND fingerprint_reader_stock >= 0 AND keyboard_rubber_stock >= 0)",
    )
    op.create_check_constraint(
        "ck_system_daily_checks_stock_alert_status", "system_daily_checks",
        "stock_alert_status IS NULL OR stock_alert_status IN ('PENDING', 'SENT', 'FAILED', 'UNCERTAIN')",
    )


def downgrade():
    op.drop_constraint("ck_system_daily_checks_stock_alert_status", "system_daily_checks", type_="check")
    op.drop_constraint("ck_system_daily_checks_stock_pair", "system_daily_checks", type_="check")
    op.drop_column("system_daily_checks", "stock_alert_status")
    op.drop_column("system_daily_checks", "keyboard_rubber_stock")
    op.drop_column("system_daily_checks", "fingerprint_reader_stock")
