"""Preserve Gasca IdSocio in expired-member snapshots and episodes.

Revision ID: svchurn113026
Revises: ccpay11232601
"""
from alembic import op
import sqlalchemy as sa

revision = "svchurn113026"
down_revision = "ccpay11232601"
branch_labels = None
depends_on = None

_TABLES = ("socios_vencidos_snapshot_rows", "socios_vencidos_cartera")


def upgrade():
    for table in _TABLES:
        op.add_column(table, sa.Column("id_socio", sa.String(64), nullable=True))
        op.create_index(f"ix_{table}_id_socio", table, ["id_socio"], unique=False)


def downgrade():
    for table in reversed(_TABLES):
        op.drop_index(f"ix_{table}_id_socio", table_name=table)
        op.drop_column(table, "id_socio")
