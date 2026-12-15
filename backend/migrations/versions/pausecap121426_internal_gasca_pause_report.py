"""Register internal GASCA pause report and minimal identity index."""
from alembic import op
import sqlalchemy as sa

revision = "pausecap121426"
down_revision = "trkfcst121126"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    result = bind.execute(sa.text("""
        INSERT INTO warehouse_report_types
            (key, label, family_id, default_source_id, default_operational_role_id,
             default_period_type, active)
        SELECT 'contratos_pausados', 'Contratos pausados (interno)',
            family_id, default_source_id, default_operational_role_id, 'rango', TRUE
        FROM warehouse_report_types WHERE key = 'socios_vencidos'
    """))
    if result.rowcount != 1:
        raise RuntimeError("Missing GASCA report catalog reference")
    op.create_table(
        "contract_pause_captures",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("warehouse_upload_id", sa.Integer(), sa.ForeignKey("warehouse_uploads.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("raw_sha256", sa.String(64), nullable=False),
        sa.Column("identity_sha256", sa.String(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False),
        sa.Column("member_ids", sa.JSON(), nullable=False),
        sa.CheckConstraint("date_from <= date_to", name="ck_contract_pause_range"),
        sa.CheckConstraint("member_count > 0 AND row_count >= member_count", name="ck_contract_pause_counts"),
    )
    op.create_index("ix_contract_pause_capture_date", "contract_pause_captures", ["date_to", "captured_at", "id"])


def downgrade():
    # Do not destroy captured evidence via rollback. The FK on report type
    # also prevents removal while any RAW upload exists.
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT EXISTS (SELECT 1 FROM contract_pause_captures)")).scalar():
        raise RuntimeError("Contract pause capture history exists; refusing destructive downgrade")
    if bind.execute(sa.text("""SELECT EXISTS (
        SELECT 1 FROM warehouse_uploads u JOIN warehouse_report_types r
        ON r.id=u.report_type_id WHERE r.key='contratos_pausados'
    )""")).scalar():
        raise RuntimeError("Contract pause RAW history exists; refusing destructive downgrade")
    op.drop_index("ix_contract_pause_capture_date", table_name="contract_pause_captures")
    op.drop_table("contract_pause_captures")
    op.execute(sa.text("DELETE FROM warehouse_report_types WHERE key = 'contratos_pausados'"))
