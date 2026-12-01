"""Preserve separate expired episodes for distinct verified member IDs.

Revision ID: svid113026episode
Revises: churnseq113026
"""
from alembic import op
import sqlalchemy as sa

revision = "svid113026episode"
down_revision = "churnseq113026"
branch_labels = None
depends_on = None
TABLE = "socios_vencidos_cartera"


def upgrade():
    # No row rewrites or FK changes. Bound the wait for the DDL lock.
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().execute(sa.text(f"""
        SELECT 1 FROM {TABLE} WHERE id_socio IS NOT NULL
        GROUP BY sucursal_key, id_socio, fecha_vencimiento_date
        HAVING count(*) > 1 LIMIT 1
    """)).scalar() is not None:
        raise RuntimeError("Existing member-episode collisions require explicit reconciliation")
    op.create_index("uq_sv_cartera_member_episode", TABLE,
                    ["sucursal_key", "id_socio", "fecha_vencimiento_date"],
                    unique=True, postgresql_where=sa.text("id_socio IS NOT NULL"))
    op.create_index("uq_sv_cartera_legacy_episode", TABLE,
                    ["sucursal_key", "pin", "fecha_vencimiento_date"],
                    unique=True, postgresql_where=sa.text("id_socio IS NULL"))
    op.create_index("ix_sv_cartera_member_latest", TABLE,
                    ["sucursal_key", "id_socio", sa.text("fecha_vencimiento_date DESC"), sa.text("id DESC")])
    op.drop_constraint("uq_socios_vencidos_cartera_episode", TABLE, type_="unique")


def downgrade():
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE")
    # Refuse a lossy downgrade. PostgreSQL rolls back the migration on error.
    if op.get_bind().execute(sa.text(f"""
        SELECT 1 FROM {TABLE}
        GROUP BY sucursal_key, pin, fecha_vencimiento_date
        HAVING count(*) > 1 LIMIT 1
    """)).scalar() is not None:
        raise RuntimeError("Cannot restore PIN uniqueness without losing member episodes")
    op.create_unique_constraint("uq_socios_vencidos_cartera_episode", TABLE,
                                ["sucursal_key", "pin", "fecha_vencimiento_date"])
    for name in ("ix_sv_cartera_member_latest", "uq_sv_cartera_legacy_episode", "uq_sv_cartera_member_episode"):
        op.drop_index(name, table_name=TABLE)
