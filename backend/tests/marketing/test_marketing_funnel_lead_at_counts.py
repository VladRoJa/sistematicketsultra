"""Conteo de leads del Funnel por leadAt, contra SQL real (SQLite en memoria)."""

from datetime import date, datetime, timezone

import pytest
from flask import Flask

from app.extensions import db
from app.models import MarketingIventasContactORM, MarketingIventasContactTagORM
from app.services import marketing_sales_funnel_cutoff_detail_service as detail
from app.services.marketing_iventas_leads_service import (
    read_iventas_funnel_lead_counts_by_branch,
)
from app.services.marketing_sales_funnel_service import (
    ORIGIN_IVENTAS_META,
    ORIGIN_IVENTAS_OTHER,
    _apply_iventas_lead_counts,
    _BranchStats,
)

DEC = date(2026, 12, 1)
CUTOFF = date(2026, 12, 30)
RUN_LEADS = 1
RUN_LEGACY = 2


def _contact(pk, contact_id, *, run, created, lead=None, first="created", ads):
    first = created if first == "created" else first
    return MarketingIventasContactORM(
        id=pk,
        sync_run_id=run,
        sucursal_id=13,
        branch_code="papalote",
        contact_id=contact_id,
        phone_mx10=f"66400000{pk:02d}",
        phone_match_status="MX10",
        created_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        created_at_local=datetime.combine(created, datetime.min.time()),
        created_date_local=created,
        first_message_at_utc=(
            datetime(2026, 1, 1, tzinfo=timezone.utc) if first else None
        ),
        first_message_at_local=(
            datetime.combine(first, datetime.min.time()) if first else None
        ),
        first_message_date_local=first,
        lead_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc) if lead else None,
        lead_at_local=(
            datetime.combine(lead, datetime.min.time()) if lead else None
        ),
        lead_date_local=lead,
        is_from_ads=ads,
        row_hash="x" * 64,
    )


@pytest.fixture()
def session():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    with app.app_context():
        db.metadata.create_all(
            db.engine,
            tables=[
                MarketingIventasContactORM.__table__,
                MarketingIventasContactTagORM.__table__,
            ],
        )
        july = date(2026, 7, 30)
        dec5 = date(2026, 12, 5)
        db.session.add_all(
            [
                _contact(1, "ad", run=1, created=dec5, lead=dec5, ads=True),
                _contact(2, "organic", run=1, created=dec5, lead=dec5, ads=False),
                _contact(3, "old-ad", run=1, created=july, lead=dec5, ads=True),
                _contact(4, "old-organic", run=1, created=july, lead=dec5, ads=False),
                _contact(
                    5, "no-first", run=1, created=dec5, lead=dec5, first=None, ads=False
                ),
                _contact(6, "legacy-ad", run=2, created=dec5, ads=True),
                _contact(7, "legacy-organic", run=2, created=dec5, ads=False),
                _contact(8, "legacy-mute", run=2, created=dec5, first=None, ads=True),
            ]
        )
        db.session.commit()
        yield db.session


def _counts(session, run):
    return read_iventas_funnel_lead_counts_by_branch(
        sync_run_id=run, date_from=DEC, date_to=CUTOFF, session=session
    )[13]


def _rows(run, **kwargs):
    return detail._lead_contact_rows(
        month_start=DEC,
        cutoff_date=CUTOFF,
        branch_ids=(13,),
        branch_names={13: "Papalote"},
        branch_id_filter=None,
        iventas_run_id=run,
        meta_only=True,
        **kwargs,
    )


def test_leads_view_counts_every_lead_regardless_of_ads_or_created_at(session):
    counts = _counts(session, RUN_LEADS)

    assert counts.leads == 5
    assert counts.ads_leads == 2
    assert counts.conversations == 5


def test_legacy_snapshot_keeps_ads_only_rule(session):
    counts = _counts(session, RUN_LEGACY)

    assert (counts.leads, counts.ads_leads, counts.conversations) == (1, 1, 2)
    assert counts.iventas_contacts == 3


@pytest.mark.parametrize("run", [RUN_LEADS, RUN_LEGACY])
def test_card_reconciles_with_detail_and_excel_rows(session, run):
    assert len(_rows(run)) == _counts(session, run).leads


def test_detail_uses_lead_date_and_real_origin(session):
    rows = {row["contact_id"]: row for row in _rows(RUN_LEADS)}

    assert rows["old-ad"]["date"] == "2026-12-05"
    assert rows["old-ad"]["origin_key"] == ORIGIN_IVENTAS_META
    assert rows["organic"]["origin_key"] == ORIGIN_IVENTAS_OTHER


def test_campaign_audience_cohort_is_unchanged(session):
    rows = _rows(RUN_LEADS, ads_cohort_only=True)

    assert [row["contact_id"] for row in rows] == ["ad"]


def test_counts_ignore_branches_outside_scope(session):
    stats = {99: _BranchStats()}

    _apply_iventas_lead_counts(
        stats,
        read_iventas_funnel_lead_counts_by_branch(
            sync_run_id=RUN_LEADS, date_from=DEC, date_to=CUTOFF, session=session
        ),
    )

    assert stats[99].leads_meta == 0
