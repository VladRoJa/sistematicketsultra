"""add iVentas leadAt and view

Revision ID: b7e4d1f9a2c6
Revises: supchatfile28
Create Date: 2026-12-30

Persist the fields added by GET /v1/integrations/contacts:

- contacts[].leadAt -> marketing_iventas_contacts.lead_at_utc / lead_at_local /
  lead_date_local (America/Tijuana)
- view -> marketing_iventas_raw_pages.provider_view

Historical rows remain NULL. The original payload is still available in
marketing_iventas_raw_pages.payload_json.
"""

from alembic import op
import sqlalchemy as sa


revision = "b7e4d1f9a2c6"
down_revision = "supchatfile28"
branch_labels = None
depends_on = None


INDEX_NAME = "ix_marketing_iventas_contacts_run_lead_date"


def upgrade():
    op.add_column(
        "marketing_iventas_raw_pages",
        sa.Column("provider_view", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "marketing_iventas_contacts",
        sa.Column("lead_at_utc", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "marketing_iventas_contacts",
        sa.Column("lead_at_local", sa.DateTime(timezone=False), nullable=True),
    )
    op.add_column(
        "marketing_iventas_contacts",
        sa.Column("lead_date_local", sa.Date(), nullable=True),
    )
    op.create_index(
        INDEX_NAME,
        "marketing_iventas_contacts",
        ["sync_run_id", "lead_date_local"],
        unique=False,
    )


def downgrade():
    op.drop_index(INDEX_NAME, table_name="marketing_iventas_contacts")
    op.drop_column("marketing_iventas_contacts", "lead_date_local")
    op.drop_column("marketing_iventas_contacts", "lead_at_local")
    op.drop_column("marketing_iventas_contacts", "lead_at_utc")
    op.drop_column("marketing_iventas_raw_pages", "provider_view")
