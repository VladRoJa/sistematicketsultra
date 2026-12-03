"""Persist explicit non-Monday first-contact pilots, retaining all other constraints."""
from alembic import op
import sqlalchemy as sa

revision = "chpilot120326"
down_revision = "retprev120126"
branch_labels = None
depends_on = None
TABLE = "marketing_churn_contacts"


def upgrade():
    op.add_column(TABLE, sa.Column("is_pilot", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.drop_constraint("ck_churn_contact_monday", TABLE, type_="check")
    op.create_check_constraint(
        "ck_churn_contact_schedule", TABLE,
        "(NOT is_pilot AND EXTRACT(ISODOW FROM business_date) = 1) OR "
        "(is_pilot AND EXTRACT(ISODOW FROM business_date) <> 1 AND stage = 1 "
        "AND campaign_id IS NOT NULL AND recipient_id IS NOT NULL)",
    )


def downgrade():
    # Fail closed rather than delete or rewrite real pilot history.
    if op.get_bind().execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM marketing_churn_contacts WHERE is_pilot)"
    )).scalar():
        raise RuntimeError("Cannot downgrade with persisted churn pilot contacts")
    op.drop_constraint("ck_churn_contact_schedule", TABLE, type_="check")
    op.create_check_constraint("ck_churn_contact_monday", TABLE,
                               "EXTRACT(ISODOW FROM business_date) = 1")
    op.drop_column(TABLE, "is_pilot")
