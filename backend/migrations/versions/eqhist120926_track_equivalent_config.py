"""Temporal equivalent members configuration, contract v1.1.

Revision ID: eqhist120926
Revises: trgm120426
Seed is frozen here, catalog-bound and never updates existing revisions.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

from alembic import op
import sqlalchemy as sa

revision = "eqhist120926"
down_revision = "trgm120426"
branch_labels = None
depends_on = None

GO = frozenset("CARROUSEL_TJ SANTA_FE INDEPENDENCIA LOMA_BONITA SEND_MXL VILLA_VERDE PABELLON_RTO SAN_LUIS".split())
PENDING = frozenset("SEND_CHIH AZAHARES_CUL MISION_ENS PAPALOTE_TJ PASEO_LA_PAZ PASEO_2000 TEC_MXL VILLAS_DEL_REY SEND_CUL STA_CATARINA IXTAPALUCA SAN_ISIDRO_CUL SEND_SALTILLO TLALNEPANTLA SALTILLO_VILLALTA METEPEC INSURGENTES SERRANIA".split())
# First confirmed operating month, not an asserted day of opening.
# Evidence: December 2025 reconciliation and operational confirmation, 2026-12-09.
OPERATING_MONTHS = {
    "METEPEC": date(2026, 1, 1),
    "SALTILLO_VILLALTA": date(2026, 1, 1),
    "TLALNEPANTLA": date(2026, 1, 1),
}
CATEGORIES = [
    (1, "wellhub", "general", "General", "10", False),
    (2, "totalpass", "go", "GO", "12", False),
    (3, "totalpass", "tp1", "TP1", "10", False),
    (4, "totalpass", "tp1_plus", "TP1+", "10", False),
    (5, "totalpass", "tp2", "TP2", "10", False),
    (6, "totalpass", "historico_estimado", "Histórico estimado", "10", True),
    (7, "totalpass", "clasificacion_pendiente", "Clasificación pendiente", "10", False),
]


def seed(bind):
    """Idempotent bootstrap; historical assignments are an explicit fixed roster."""
    meta = sa.MetaData()
    tables = {name: sa.Table("track_equivalent_" + name, meta, autoload_with=bind)
              for name in ("state", "audit", "categories", "factors", "assignments", "operating_months")}
    # A populated singleton means initialization already happened. Never reseed
    # deleted/changed operational configuration or overwrite later revisions.
    if bind.execute(sa.select(tables["state"].c.id)).first():
        return
    bind.execute(tables["audit"].insert().values(
        version=1, actor_id=None, created_at=datetime.now(timezone.utc), operation="seed",
        reason="Contrato v1.1; histórico analítico estimado; sin atribuir planes no verificados",
        before_json={}, after_json={"categories": [list(c) for c in CATEGORIES], "roster": sorted(GO | PENDING),
                                    "operating_months": {b: v.strftime("%Y-%m") for b, v in OPERATING_MONTHS.items()}},
    ))
    for cid, provider, key, name, divisor, estimated in CATEGORIES:
        bind.execute(tables["categories"].insert().values(
            id=cid, provider=provider, key=key, name=name, active=True, estimated=estimated))
        bind.execute(tables["factors"].insert().values(
            category_id=cid, effective_from=date(2025, 1, 1), version=1, divisor=Decimal(divisor)))
    catalog = sa.Table("track_branch_catalog", meta, autoload_with=bind)
    canons = set(bind.execute(sa.select(catalog.c.sucursal_canon)).scalars())
    operating = [dict(branch=b, first_operating_month=month,
                      evidence="Operational confirmation 2026-12-09; month precision")
                 for b, month in sorted(OPERATING_MONTHS.items()) if b in canons]
    if operating:
        bind.execute(tables["operating_months"].insert(), operating)
    assignments = []
    for branch in sorted(canons):
        assignments.append(dict(branch=branch, provider="wellhub", category_id=1,
                                effective_from=date(2025, 1, 1), version=1))
        if branch in GO | PENDING:
            assignments.extend([
                dict(branch=branch, provider="totalpass", category_id=6, effective_from=date(2025, 1, 1), version=1),
                dict(branch=branch, provider="totalpass", category_id=2 if branch in GO else 7, effective_from=date(2026, 4, 1), version=1),
            ])
    if assignments:
        bind.execute(tables["assignments"].insert(), assignments)
    bind.execute(tables["state"].insert().values(id=1, version=1))


def upgrade():
    op.create_table("track_equivalent_state",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1 AND version >= 1", name="ck_eq_state"))
    op.create_table("track_equivalent_audit",
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False), sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("before_json", sa.JSON(), nullable=False), sa.Column("after_json", sa.JSON(), nullable=False))
    op.create_table("track_equivalent_categories",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("key", sa.String(64), nullable=False), sa.Column("name", sa.String(120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False), sa.Column("estimated", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("provider", "key", name="uq_eq_category_key"),
        sa.UniqueConstraint("id", "provider", name="uq_eq_category_provider"),
        sa.CheckConstraint("provider IN ('wellhub', 'totalpass')", name="ck_eq_provider"))
    op.create_table("track_equivalent_factors",
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("track_equivalent_categories.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("effective_from", sa.Date(), primary_key=True),
        sa.Column("version", sa.Integer(), sa.ForeignKey("track_equivalent_audit.version", ondelete="RESTRICT"), primary_key=True),
        sa.Column("divisor", sa.Numeric(12, 4), nullable=False),
        sa.CheckConstraint("divisor > 0 AND divisor <= 99999999.9999", name="ck_eq_divisor"))
    op.create_table("track_equivalent_assignments",
        sa.Column("branch", sa.Text(), sa.ForeignKey("track_branch_catalog.sucursal_canon", ondelete="RESTRICT"), primary_key=True),
        sa.Column("provider", sa.String(16), primary_key=True), sa.Column("effective_from", sa.Date(), primary_key=True),
        sa.Column("version", sa.Integer(), sa.ForeignKey("track_equivalent_audit.version", ondelete="RESTRICT"), primary_key=True),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["category_id", "provider"], ["track_equivalent_categories.id", "track_equivalent_categories.provider"], ondelete="RESTRICT"))
    op.create_table("track_equivalent_operating_months",
        sa.Column("branch", sa.Text(), sa.ForeignKey("track_branch_catalog.sucursal_canon", ondelete="RESTRICT"), primary_key=True),
        sa.Column("first_operating_month", sa.Date(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False))
    # Monthly boundaries enforced in DB as well as API. SQLite is used only for
    # isolated structural QA; PostgreSQL is the deployment target.
    if op.get_bind().dialect.name == "postgresql":
        for table in ("track_equivalent_factors", "track_equivalent_assignments"):
            op.create_check_constraint("ck_" + table + "_month", table, "EXTRACT(DAY FROM effective_from) = 1")
        op.create_check_constraint("ck_eq_operating_month", "track_equivalent_operating_months",
                                   "EXTRACT(DAY FROM first_operating_month) = 1")
    seed(op.get_bind())


def downgrade():
    # Do not discard operational audit history during an accidental downgrade.
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT version FROM track_equivalent_state WHERE id=1")).scalar_one() != 1:
        raise RuntimeError("Exportar y preservar auditoría operativa antes de revertir esta migración.")
    for table in ("operating_months", "assignments", "factors", "categories", "audit", "state"):
        op.drop_table("track_equivalent_" + table)
