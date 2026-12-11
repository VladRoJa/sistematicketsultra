"""Freeze prospective income forecast evidence alongside the Track version.

Revision ID: trkfcst121126
Revises: ivfx121126
"""
from alembic import op
import sqlalchemy as sa

revision = "trkfcst121126"
down_revision = "ivfx121126"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("track_daily_versions", sa.Column("income_forecast_policy_version", sa.String(64), nullable=True))
    op.add_column("track_daily_versions", sa.Column("income_forecast_published_at_utc", sa.DateTime(timezone=True), nullable=True))
    op.add_column("track_daily_versions", sa.Column("income_forecast_origin_version_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_track_versions_income_forecast_origin",
        "track_daily_versions", "track_daily_versions",
        ["income_forecast_origin_version_id"], ["id"], ondelete="SET NULL",
    )
    op.create_table(
        "track_income_forecast_emissions",
        sa.Column("version_id", sa.BigInteger(), sa.ForeignKey("track_daily_versions.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("track_date", sa.Date(), nullable=False),
        sa.Column("captured_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.CheckConstraint("payload_sha256 ~ '^[0-9a-f]{64}$'", name="ck_track_income_emission_sha256"),
    )
    op.create_index("ix_track_income_forecast_emissions_date", "track_income_forecast_emissions", ["track_date"])
    op.execute("""
    CREATE FUNCTION track_income_forecast_version_guard() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF OLD.income_forecast_policy_version IS NULL AND NEW.income_forecast_policy_version IS NOT NULL
          AND (OLD.status <> 'running' OR NEW.status <> 'running') THEN
            RAISE EXCEPTION 'Forecast policy requires a running version';
        END IF;
        IF OLD.income_forecast_policy_version IS NOT NULL
          AND NEW.income_forecast_policy_version IS DISTINCT FROM OLD.income_forecast_policy_version THEN
            RAISE EXCEPTION 'Forecast version policy is immutable';
        END IF;
        IF OLD.income_forecast_published_at_utc IS NOT NULL
          AND NEW.income_forecast_published_at_utc IS DISTINCT FROM OLD.income_forecast_published_at_utc THEN
            RAISE EXCEPTION 'Forecast publication time is immutable';
        END IF;
        IF OLD.income_forecast_published_at_utc IS NULL
          AND NEW.income_forecast_published_at_utc IS NOT NULL
          AND (NEW.status <> 'success' OR NEW.income_forecast_policy_version IS NULL) THEN
            RAISE EXCEPTION 'Forecast publication requires a successful version';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER track_income_forecast_version_guard
    BEFORE UPDATE ON track_daily_versions
    FOR EACH ROW EXECUTE FUNCTION track_income_forecast_version_guard();
    """)
    op.execute("""
    CREATE FUNCTION track_income_forecast_emission_guard() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP <> 'INSERT' THEN
            RAISE EXCEPTION 'Track income forecast evidence is immutable';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM track_daily_versions v
            JOIN track_version_roster_snapshots r ON r.version_id = v.id
            WHERE v.id = NEW.version_id AND v.track_date = NEW.track_date
              AND v.status = 'running' AND r.sealed_at_utc IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'Forecast evidence requires a running version and sealed roster';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER track_income_forecast_emission_guard
    BEFORE INSERT OR UPDATE OR DELETE ON track_income_forecast_emissions
    FOR EACH ROW EXECUTE FUNCTION track_income_forecast_emission_guard();
    """)


def downgrade():
    op.execute("DROP TRIGGER track_income_forecast_version_guard ON track_daily_versions")
    op.execute("DROP FUNCTION track_income_forecast_version_guard()")
    op.execute("DROP TRIGGER track_income_forecast_emission_guard ON track_income_forecast_emissions")
    op.execute("DROP FUNCTION track_income_forecast_emission_guard()")
    op.drop_index("ix_track_income_forecast_emissions_date", table_name="track_income_forecast_emissions")
    op.drop_table("track_income_forecast_emissions")
    op.drop_constraint("fk_track_versions_income_forecast_origin", "track_daily_versions", type_="foreignkey")
    op.drop_column("track_daily_versions", "income_forecast_origin_version_id")
    op.drop_column("track_daily_versions", "income_forecast_published_at_utc")
    op.drop_column("track_daily_versions", "income_forecast_policy_version")
