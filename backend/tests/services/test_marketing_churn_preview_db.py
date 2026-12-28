"""Database contract for read-only churn preview, synthetic data only."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
import os
import uuid

import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.warehouse import (
    SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
    SociosVencidosSnapshotORM as ExpiredSnapshot,
    SociosVencidosCarteraORM as Episode,
)
from app.models.marketing import MarketingCampaignV2BlacklistORM as Blacklist
from app.services.marketing_churn_preview_service import ChurnPreviewError, preview_monthly_churn

TODAY = date(2026, 11, 30)
END = date(2026, 11, 29)
PRIOR = date(2026, 10, 31)
NOW = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)


@contextmanager
def synthetic_session(url="sqlite:///:memory:"):
    parsed = make_url(url)
    is_pg = parsed.drivername.startswith("postgresql")
    if is_pg and (parsed.host not in {"localhost", "127.0.0.1"} or parsed.database != "churn_preview_ci"):
        raise AssertionError("Refusing non-isolated PostgreSQL connection")
    if not is_pg and url != "sqlite:///:memory:":
        raise AssertionError("Only an in-memory SQLite database is supported locally")
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                if is_pg:
                    assert int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000 == 16
                    schema = "churn_" + uuid.uuid4().hex
                    conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                    conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                else:
                    # Existing identity resolver uses PostgreSQL btrim.
                    conn.connection.driver_connection.create_function(
                        "btrim", 1, lambda v: v.strip() if v is not None else None, deterministic=True
                    )
                conn.exec_driver_sql("CREATE TABLE warehouse_uploads (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql("INSERT INTO warehouse_uploads VALUES (1),(2),(3),(4)")
                for model in (ActiveSnapshot, ActiveRow, ExpiredSnapshot, Episode, Blacklist):
                    model.__table__.create(conn)
                with Session(bind=conn, autoflush=False) as session:
                    yield session
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def seed(session):
    def put(model, **values):
        session.execute(sa.insert(model.__table__).values(**values))

    for ident, day, canonical, count in [(1, PRIOR, True, 2), (2, TODAY, True, 2), (4, PRIOR, False, 1)]:
        put(ActiveSnapshot, id=ident, warehouse_upload_id=ident, report_type_key="socios_activos",
            cutoff_date=day, captured_at=NOW, snapshot_kind="daily", is_canonical=canonical,
            row_count_valid=count, row_count_detected=count, row_count_rejected=0,
            created_at=NOW, updated_at=NOW)

    for ident, snap, member, branch, tariff, kpi in [
        (1,1,"9001","A","MENSUAL",True),
        (2,1,"9002","A","REWARDS",False),
        (3,2,"1003","B","MENSUAL",True),  # recovered even with changed branch and PIN
        (4,2,"9003","A","MENSUAL",True),
        (5,4,"9004","A","MENSUAL",False), # noncanonical conflicting source
    ]:
        put(ActiveRow, id=ident, snapshot_id=snap, row_index=ident, id_socio=member,
            pin=str(90000+ident), nombre="Synthetic", sucursal_raw=branch, tarifa=tariff,
            fecha_vencimiento_local=datetime(2026,12,31), fecha_vencimiento_date=date(2026,12,31),
            aplica_kpi_raw="Si" if kpi else "No", aplica_kpi=kpi,
            row_hash="a"*64, created_at=NOW, updated_at=NOW)

    put(ExpiredSnapshot, id=3, warehouse_upload_id=3, report_type_key="socios_vencidos",
        date_from=TODAY.replace(day=1), date_to=END, captured_at=NOW,
        row_count_detected=8, row_count_valid=8, row_count_rejected=0,
        row_storage_mode="CARTERA_ONLY", cartera_inserted_count=8,
        cartera_updated_count=0, cartera_existing_count=0, created_at=NOW, updated_at=NOW)

    for ident, tariff, debt, member, phone in [
        (1,"MENSUAL",0,"1001","6861000001"),
        (2,"MENSUAL",100,"1002","6861000002"),
        (3,"MENSUAL",0,"1003","6861000003"),
        (4,"REWARDS",0,"1004","6861000004"),
        (5,"MENSUAL",0,None,"6861000005"),
        (6,"MENSUAL",0,"1006","6861000006"),
        (7,"MENSUAL",0,"1007","6861000007"),
        (8,"MENSUAL",0,"1008","526861000007"),
    ]:
        put(Episode, id=ident, sucursal_raw="A", sucursal_key="A", pin=str(ident),
            id_socio=member, nombre="Synthetic", edad_status="MISSING",
            fecha_vencimiento_local=datetime(2026,11,29), fecha_vencimiento_date=END,
            tarifa=tariff, telefono_raw=phone, telefono_digits=phone, adeudo=debt,
            row_hash="b"*64, first_seen_at=NOW, last_seen_at=NOW,
            first_source_snapshot_id=3, last_source_snapshot_id=3)
    put(Blacklist, id=1, phone_mx10="6861000006", created_at=NOW)


def check_preview(url="sqlite:///:memory:"):
    with synthetic_session(url) as session:
        seed(session)
        # Distinct known members can legitimately share a branch/PIN/date.
        session.execute(sa.update(Episode.__table__).where(Episode.id == 2).values(pin="1"))
        result = preview_monthly_churn(business_date=TODAY, date_to=END, session=session)
        assert result["sources"]["kpi_snapshot_id"] == 1
        assert result["sources"]["current_active_snapshot_id"] == 2
        assert result["sources"]["coverage_snapshot_ids"] == [3]
        assert result["counts"] == {
            "ACTIVE_CONFIRMED": 1, "BLACKLISTED_PHONE": 1,
            "KPI_EXCLUDED": 1, "MISSING_MEMBER_ID": 1,
            "POTENTIAL_A": 1, "POTENTIAL_B": 1, "SHARED_PHONE": 2,
        }
        assert result["potential"] == 2 and result["dispatchable_count"] == 0
        assert result["send_authorized"] is False
        assert "6861000001" not in str(result)
        # The file ends on the 29th: never pretend to cover day 30.
        try:
            preview_monthly_churn(business_date=TODAY, date_to=TODAY, session=session)
        except ChurnPreviewError as exc:
            assert "coverage gap" in str(exc)
        else:
            raise AssertionError("Missing source day was accepted")
        # A noncanonical fallback cannot replace the official prior closing snapshot.
        session.execute(sa.update(ActiveSnapshot.__table__).where(ActiveSnapshot.id == 1).values(is_canonical=False))
        try:
            preview_monthly_churn(business_date=TODAY, date_to=END, session=session)
        except ChurnPreviewError as exc:
            assert "canonical active snapshot" in str(exc)
        else:
            raise AssertionError("Noncanonical closing snapshot was accepted")


def test_preview_sqlite_synthetic():
    check_preview()


def test_preview_postgresql_synthetic():
    import pytest
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    check_preview(url)

def test_id_socio_migration_postgresql_synthetic(monkeypatch):
    """Exercise real migration DDL and legacy row preservation on isolated PG16."""
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from migrations.versions import svchurn113026_id_socio as migration

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    parsed = make_url(url)
    assert parsed.drivername.startswith("postgresql")
    assert parsed.host in {"localhost", "127.0.0.1"}
    assert parsed.database == "churn_preview_ci"
    engine = sa.create_engine(url)
    tables = ("socios_vencidos_snapshot_rows", "socios_vencidos_cartera")
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                assert int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000 == 16
                schema = "churn_migration_" + uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                for table in tables:
                    conn.exec_driver_sql(f"CREATE TABLE {table} (id BIGINT PRIMARY KEY, pin VARCHAR(64) NOT NULL)")
                    conn.exec_driver_sql(f"INSERT INTO {table} VALUES (1, 'legacy')")
                monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
                migration.upgrade()
                inspector = sa.inspect(conn)
                for table in tables:
                    columns = {c["name"]: c for c in inspector.get_columns(table)}
                    assert columns["id_socio"]["nullable"] is True
                    assert columns["id_socio"]["type"].length == 64
                    assert any(i["column_names"] == ["id_socio"] and not i["unique"]
                               for i in inspector.get_indexes(table))
                    assert conn.exec_driver_sql(f"SELECT pin, id_socio FROM {table}").one() == ("legacy", None)
                migration.downgrade()
                inspector = sa.inspect(conn)
                for table in tables:
                    assert {c["name"] for c in inspector.get_columns(table)} == {"id", "pin"}
                    assert conn.exec_driver_sql(f"SELECT pin FROM {table}").scalar_one() == "legacy"
            finally:
                transaction.rollback()
    finally:
        engine.dispose()

def test_weekly_history_constraints_postgresql(monkeypatch):
    """Test the real P2 migration, Monday/member uniqueness and history linkage."""
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy.exc import IntegrityError
    from migrations.versions import churnseq113026_contact as migration, chpilot120326 as pilot_migration
    from app.models.marketing import MarketingChurnContactORM as Contact
    from app.services.marketing_churn_weekly_plan import preview_weekly_churn
    from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as session:
        seed(session)
        conn = session.connection()
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_campaigns (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_recipients (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_campaigns VALUES (101)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_recipients VALUES (201)")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        monkeypatch.setattr(pilot_migration, "op", Operations(MigrationContext.configure(conn)))
        pilot_migration.upgrade()
        def insert(**changes):
            values = dict(business_date=date(2026, 11, 23), episode_id=1, member_id="1001",
                          branch_key="A", segment="A", stage=1, status="SUBMITTED",
                          campaign_id=101, recipient_id=201)
            values.update(changes)
            session.execute(sa.insert(Contact.__table__).values(**values))

        insert()
        for changes in (
            dict(episode_id=2, segment="B", campaign_id=None, recipient_id=None, status="RESERVED"),
            dict(business_date=date(2026, 11, 24), member_id="9999", status="RESERVED", recipient_id=None),
            dict(business_date=date(2026, 11, 30), member_id="9999", recipient_id=None),
        ):
            with pytest.raises(IntegrityError), session.begin_nested():
                insert(**changes)
        insert(business_date=date(2026, 11, 23), episode_id=2, member_id="1002",
               segment="B", status="REVIEW_REQUIRED", campaign_id=None, recipient_id=None)
        result = preview_weekly_churn(business_date=TODAY, date_to=END,
                                      cadence=CADENCE_LAST_MONDAY, session=session)
        assert result["sequence_cohorts"] == {"A": {"A2": 1}}
        assert result["sequence_blocked"] == {"PREVIOUS_CONTACT_UNRESOLVED": 1}
        assert result["send_authorized"] is False
        pilot_migration.downgrade()
        migration.downgrade()
        assert not sa.inspect(conn).has_table("marketing_churn_contacts")

def test_churn_freeze_and_weekly_ledger_are_atomic_postgresql(monkeypatch):
    """Real importer and migration, one member cannot be frozen into two cohorts."""
    import pytest
    from sqlalchemy.exc import IntegrityError
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from migrations.versions import churnseq113026_contact as migration, chpilot120326 as pilot_migration
    from app.models.sucursal_model import Sucursal
    from app.models.warehouse import TrackBranchCatalogORM, TrackBranchAliasORM
    from app.models.marketing import (
        MarketingCampaignV2ChannelBindingORM as Binding,
        MarketingCampaignV2TemplateORM as Template,
        MarketingCampaignV2ORM as Campaign,
        MarketingCampaignV2RecipientORM as Recipient,
        MarketingCampaignV2RecipientEvidenceORM as Evidence,
        MarketingChurnContactORM as Contact,
    )
    from app.services.marketing_churn_campaign_service import _freeze_verified_cohort
    from app.services.marketing_churn_eligibility import ChurnCandidate
    from app.services.marketing_churn_weekly_plan import PlannedContact

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as parent:
        seed(parent)
        conn = parent.connection()
        for model in (Sucursal, TrackBranchCatalogORM, TrackBranchAliasORM, Binding,
                      Template, Campaign, Recipient, Evidence):
            model.__table__.create(conn)
        conn.exec_driver_sql("INSERT INTO users VALUES (47)")
        conn.execute(sa.insert(Sucursal.__table__).values(
            sucursal_id=16, serie="QA", sucursal="A", estado="QA", municipio="QA",
            direccion="QA", operational_status="ACTIVA", is_demo=False,
        ))
        conn.execute(sa.insert(TrackBranchCatalogORM.__table__).values(
            sucursal_canon="A", sucursal_id=16, track_label="A", display_order=1,
            is_track_active=True,
        ))
        conn.execute(sa.insert(Binding.__table__).values(
            id=1, provider="IVENTAS", sucursal_id=16, sucursal_canon="A",
            provider_channel_id="synthetic-channel", is_active=True, is_default=True,
            created_by_user_id=47, updated_by_user_id=47,
        ))
        conn.execute(sa.insert(Template.__table__).values(
            id=1, provider="IVENTAS", template_name="synthetic_churn_a1",
            label="QA", is_active=True, purposes_json=["REACTIVATION"],
            variables_json={"1":"member_id"}, compatible_channel_ids_json=["synthetic-channel"],
            created_by_user_id=47, updated_by_user_id=47,
        ))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        monkeypatch.setattr(pilot_migration, "op", Operations(MigrationContext.configure(conn)))
        pilot_migration.upgrade()
        candidate = ChurnCandidate(1, "1001", "A", "A")
        # Independent savepoints simulate importer commits without touching the
        # surrounding disposable schema transaction.
        with Session(bind=conn, join_transaction_mode="create_savepoint") as active:
            args = dict(day=TODAY, branch_key="A", canonical_branch="A", template_id=1,
                        sources={"kpi_snapshot_id":1,"current_active_snapshot_id":2},
                        actor_id=47, session=active)
            result = _freeze_verified_cohort(**args, stage="A1",
                                              planned=[PlannedContact(candidate, 1)])
            assert result["send_authorized"] is False
            contact = active.query(Contact).one()
            assert contact.status == "LINKED" and contact.member_id == "1001"
            assert contact.campaign_id == result["campaign_id"]
            recipient = active.query(Recipient).one()
            assert recipient.id == contact.recipient_id
            assert recipient.socios_vencidos_cartera_id == 1
            # A distinct cohort name is not enough to bypass the weekly constraint.
            with pytest.raises(IntegrityError):
                _freeze_verified_cohort(**args, stage="A2",
                                        planned=[PlannedContact(candidate, 2)])
            assert active.query(Campaign).count() == 1
            assert active.query(Recipient).count() == 1
            assert active.query(Contact).count() == 1
            assert contact.is_pilot is False

            # Regression for the production failure: real Thursday freeze, not a mocked insert.
            pilot_day = date(2026, 12, 3)
            active.execute(sa.update(Episode.__table__).where(Episode.id == 2).values(
                fecha_vencimiento_date=date(2026,12,1),
                fecha_vencimiento_local=datetime(2026,12,1),
            ))
            active.commit()
            pilot_args = {**args, "day":pilot_day, "sources":{**args["sources"], "pilot_limit":598}}
            pilot_entry = PlannedContact(ChurnCandidate(2,"1002","A","B"),1)
            pilot_result = _freeze_verified_cohort(**pilot_args, stage="B1", planned=[pilot_entry])
            row = active.query(Contact).filter(Contact.business_date == pilot_day).one()
            assert row.is_pilot is True and row.stage == 1 and row.business_date == pilot_day
            assert row.campaign_id == pilot_result["campaign_id"]
            assert active.query(Campaign).count() == 2
            assert active.query(Recipient).count() == 2
            assert active.query(Contact).count() == 2
            for changes in ({"is_pilot":False}, {"stage":2},
                            {"campaign_id":None}, {"business_date":TODAY}):
                with pytest.raises(IntegrityError), active.begin_nested():
                    active.execute(sa.update(Contact.__table__).where(Contact.id == row.id).values(**changes))
            with pytest.raises(RuntimeError, match="persisted churn pilot"):
                pilot_migration.downgrade()


def test_fresh_monthly_observations_and_preview_audit_postgresql():
    import pytest
    from datetime import timedelta
    from app.models.warehouse import WarehouseAuditLogORM as Audit
    from app.services.marketing_churn_operational_gates import (
        ChurnSettings, ChurnOperationalBlocked, fresh_monthly_snapshots, fresh_current_active_snapshot, monthly_expired_windows,
    )
    from app.services.automation_control.churn_observation_service import _read_start
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as session:
        seed(session)
        settings = ChurnSettings("PREVIEW", TODAY, 47, ("A",), {}, 120, "LAST_MONDAY_V1")
        at = NOW + timedelta(minutes=5)
        with pytest.raises(ChurnOperationalBlocked, match="MONTHLY_EXPIRED_REFRESH_REQUIRED"):
            fresh_monthly_snapshots(now=at, max_age_minutes=120, session=session)
        conn = session.connection()
        Audit.__table__.create(conn)
        conn.exec_driver_sql("INSERT INTO users VALUES (47)")
        from app.warehouse.services.socios_vencidos_churn_range import churn_request_metadata
        windows = monthly_expired_windows(TODAY)
        # Real PG: five independently ingested nonoverlapping fresh ranges.
        # Spread the eight existing episodes over all five ranges.
        for index,(start,end) in enumerate(windows):
            ident = 10+index
            upload = 10+index
            session.execute(sa.text("INSERT INTO warehouse_uploads VALUES (:id)"),{"id":upload})
            count = 1 if index<4 else 4
            session.execute(sa.insert(ExpiredSnapshot.__table__).values(
                id=ident,warehouse_upload_id=upload,report_type_key="socios_vencidos",
                date_from=start,date_to=end,captured_at=NOW,row_count_detected=count,
                row_count_valid=count,row_count_rejected=0,row_storage_mode="CARTERA_ONLY",
                cartera_inserted_count=0,cartera_updated_count=count,cartera_existing_count=0,
                created_at=NOW,updated_at=NOW))
            session.execute(sa.insert(Audit.__table__).values(
                id=100+index,upload_id=upload,action="UPLOAD",performed_by_user_id=47,
                created_at=NOW,details={
                    "trigger_source":"churn_monthly_refresh","report_type_key":"socios_vencidos",
                    "upload_origin":"internal_pipeline","source_key":"gasca",
                    "date_from":start.isoformat(),"date_to":end.isoformat(),
                    **churn_request_metadata(start,end),
                }))
            episode_filter = Episode.id == index+1 if index<4 else Episode.id>=5
            session.execute(sa.update(Episode.__table__).where(episode_filter).values(
                last_source_snapshot_id=ident,fecha_vencimiento_date=end,
                fecha_vencimiento_local=datetime.combine(end,datetime.min.time())))
        session.expire_all()
        ids,branches = fresh_monthly_snapshots(now=at,max_age_minutes=120,session=session)
        assert ids==[10,11,12,13,14] and branches=={"A"}
        assert fresh_current_active_snapshot(now=at, settings=settings, session=session).id == 2
        result=preview_monthly_churn(business_date=TODAY,date_to=TODAY,session=session,
                                     fresh_expired_snapshot_ids=ids)
        assert result["sources"]["coverage_snapshot_ids"]==ids
        assert result["sources"]["fresh_expired_snapshot_ids"]==ids
        assert result["potential"]==2 and result["send_authorized"] is False
        with pytest.raises(ChurnPreviewError,match="Invalid fresh expired source coverage"):
            preview_monthly_churn(business_date=TODAY,date_to=TODAY,session=session,
                                  fresh_expired_snapshot_ids=ids[:-1])
        # A geometrically valid snapshot without the corrected capture evidence is unsafe.
        previous_audit = session.get(Audit,100)
        original_details = dict(previous_audit.details)
        previous_audit.details = {**original_details,"gasca_request_date_offset_days":0}
        session.flush()
        with pytest.raises(ChurnOperationalBlocked,match="provenance"):
            fresh_monthly_snapshots(now=at,max_age_minutes=120,session=session)
        previous_audit.details = original_details
        session.flush()
        # A source that overwrites an episode across a window boundary is not complete.
        session.execute(sa.update(Episode.__table__).where(Episode.id==1).values(
            fecha_vencimiento_date=date(2026,11,8),fecha_vencimiento_local=datetime(2026,11,8)))
        session.expire_all()
        with pytest.raises(ChurnOperationalBlocked,match="MONTHLY_EXPIRED_OBSERVATIONS_INCOMPLETE"):
            fresh_monthly_snapshots(now=at,max_age_minutes=120,session=session)
        session.execute(sa.update(Episode.__table__).where(Episode.id==1).values(
            fecha_vencimiento_date=date(2026,11,7),fecha_vencimiento_local=datetime(2026,11,7)))
        session.execute(sa.update(ExpiredSnapshot.__table__).where(ExpiredSnapshot.id==10).values(row_count_valid=2))
        session.expire_all()
        with pytest.raises(ChurnOperationalBlocked,match="MONTHLY_EXPIRED_OBSERVATIONS_INCOMPLETE"):
            fresh_monthly_snapshots(now=at,max_age_minutes=120,session=session)
        session.execute(sa.update(ExpiredSnapshot.__table__).where(ExpiredSnapshot.id==10).values(
            row_count_valid=1,captured_at=NOW-timedelta(minutes=121)))
        session.expire_all()
        with pytest.raises(ChurnOperationalBlocked,match="MONTHLY_EXPIRED_REFRESH_REQUIRED"):
            fresh_monthly_snapshots(now=at,max_age_minutes=120,session=session)
        common = {"source":"reports_scheduler","job_key":"reports.churn_mensual_iventas",
                  "business_date":TODAY.isoformat(),"mode":"PREVIEW"}
        for ident, extra in [
            (1,{"status":"STARTED"}),
            (2,{"status":"COHORT","start_run_id":1,"cohort":{"status":"PREVIEW_READY","recipients":2}}),
            (3,{"status":"PREVIEW_COMPLETED","start_run_id":1,"counts":{"potential":2,"cohorts":1}}),
        ]:
            session.execute(sa.insert(Audit.__table__).values(
                id=ident, action="CHURN_WEEKLY_RUN", performed_by_user_id=47,
                created_at=NOW, details={**common,**extra}))
        observed = _read_start(session.get(Audit,1),session)
        assert observed["status_raw"] == "COMPLETED"
        assert observed["evidence_type"] == "CHURN_PREVIEW_ONLY"
        assert observed["counts"]["cohorts_preview_ready"] == 1
        assert observed["counts"].get("recipients_submitted",0) == 0


def test_member_episode_migration_and_reingest_postgresql(monkeypatch):
    """Real PG16 DDL and repository: preserve PK/FK identities, disjoint member/legacy."""
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from migrations.versions import svid113026_episode as migration
    from app.warehouse.services import socios_vencidos_repository as repository
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as session:
        seed(session)
        conn = session.connection()
        for name in ("uq_sv_cartera_member_episode","uq_sv_cartera_legacy_episode","ix_sv_cartera_member_latest"):
            conn.exec_driver_sql(f"DROP INDEX {name}")
        conn.exec_driver_sql("ALTER TABLE socios_vencidos_cartera ADD CONSTRAINT uq_socios_vencidos_cartera_episode UNIQUE(sucursal_key,pin,fecha_vencimiento_date)")
        conn.exec_driver_sql("CREATE TABLE synthetic_historical_reference (episode_id BIGINT REFERENCES socios_vencidos_cartera(id))")
        conn.exec_driver_sql("INSERT INTO synthetic_historical_reference VALUES (1),(5)")
        monkeypatch.setattr(migration,"op",Operations(MigrationContext.configure(conn)))
        # Old schema permits same ID/date with different PIN; never silently merge it.
        conn.exec_driver_sql("UPDATE socios_vencidos_cartera SET id_socio='1001' WHERE id=2")
        with pytest.raises(RuntimeError,match="explicit reconciliation"):
            migration.upgrade()
        conn.exec_driver_sql("UPDATE socios_vencidos_cartera SET id_socio='1002' WHERE id=2")
        migration.upgrade()
        migration.downgrade()  # safe before any new collisions
        migration.upgrade()
        before = session.get(Episode,1)
        legacy = session.get(Episode,5)
        assert before.id_socio=="1001" and legacy.id_socio is None
        # Existing episode 1 and a second verified person sharing its PIN/date.
        def payload(member, pin, digest):
            return repository._normalize_row({
                "row_index":0,"pin":pin,"id_socio":member,"nombre":"Synthetic",
                "edad_status":"MISSING","fecha_vencimiento_local":datetime(2026,11,29),
                "fecha_vencimiento_date":END,"tarifa":"MENSUAL","sucursal_raw":"A",
                "telefono_digits":"6861000020","adeudo":0,"row_hash":digest*64,
            })
        conn.exec_driver_sql("SELECT setval(pg_get_serial_sequence('socios_vencidos_cartera','id'),100)")
        counts = repository._upsert_cartera_rows(snapshot_id=3,observed_at=NOW,
            rows=[payload("1001","1","c"),payload("2001","1","d"),
                  payload("2005","5","e")],session=session)
        assert counts == {"inserted":2,"updated":1,"existing":0}
        assert session.query(Episode).filter_by(sucursal_key="A",pin="1",fecha_vencimiento_date=END).count()==2
        assert session.get(Episode,5).id_socio is None
        assert conn.exec_driver_sql("SELECT episode_id FROM synthetic_historical_reference ORDER BY episode_id").scalars().all()==[1,5]
        assert before.id==1 and before.id_socio=="1001"
        from app.warehouse.services import socios_vencidos_current_status_resolver as resolver
        from app.services.marketing_reactivation_candidate_query import build_latest_operational_episode_query
        latest = build_latest_operational_episode_query(session=session,date_from=TODAY.replace(day=1),date_to=TODAY).all()
        assert {r.id_socio for r in latest} >= {"1001","2001","2005"}
        assert 5 not in {r.id for r in latest}
        linked_status = resolver.resolve_socios_vencidos_rows_with_context(
            vencidos_rows=[legacy],context=resolver.SociosVencidosCurrentStatusContext(2,TODAY.isoformat()),session=session)[0]
        assert linked_status.status == resolver.STATUS_AMBIGUOUS and linked_status.active_id_socio is None
        counts = repository._upsert_cartera_rows(snapshot_id=3,observed_at=NOW,
            rows=[payload("2001","CHANGED","f")],session=session)
        assert counts["updated"]==1
        assert session.query(Episode).filter_by(id_socio="2001").one().pin=="CHANGED"
        with pytest.raises(RuntimeError,match="without losing"):
            migration.downgrade()
        assert session.query(Episode).count()==10
        # Database constraints, not just the Python lookup, reject duplicate identities.
        with pytest.raises(sa.exc.IntegrityError), session.begin_nested():
            conn.exec_driver_sql("UPDATE socios_vencidos_cartera SET id_socio='1001' WHERE id_socio='2001'")

def check_current_kpi_fallback(url="sqlite:///:memory:"):
    with synthetic_session(url) as session:
        seed(session)
        # Introduce a tariff only in the exact current canonical roster.
        session.execute(sa.update(ActiveRow.__table__).where(ActiveRow.id==4).values(tarifa="ESTUDIANTE SC"))
        session.execute(sa.update(Episode.__table__).where(Episode.id.in_([1,2,3])).values(tarifa="ESTUDIANTE SC"))
        result=preview_monthly_churn(business_date=TODAY,date_to=END,session=session)
        assert result["potential"]==2 and result["counts"]["ACTIVE_CONFIRMED"]==1
        assert result["sources"]["kpi_snapshot_id"]==1
        assert result["sources"]["current_active_snapshot_id"]==2
        evidence=result["sources"]["kpi_classification"]
        assert evidence["current_day_tariffs"]=={"ESTUDIANTE SC":"ELIGIBLE"}
        assert result["kpi_episodes_by_source"]["CURRENT_DAY"]=={"ELIGIBLE":3}
        assert result["send_authorized"] is False
        # A previously unknown tariff is excluded if current evidence is incomplete.
        session.execute(sa.update(ActiveSnapshot.__table__).where(ActiveSnapshot.id==2)
                        .values(row_count_detected=3,row_count_rejected=1))
        result=preview_monthly_churn(business_date=TODAY,date_to=END,session=session)
        assert result["potential"]==0 and result["counts"]["KPI_UNCLASSIFIED"]==3
        assert not result["sources"]["kpi_classification"]["fallback_allowed"]
        # Contradictory evidence across snapshots excludes even a prior KPI YES.
        session.execute(sa.update(ActiveSnapshot.__table__).where(ActiveSnapshot.id==2)
                        .values(row_count_detected=2,row_count_rejected=0))
        session.execute(sa.update(ActiveRow.__table__).where(ActiveRow.id==1)
                        .values(tarifa="ESTUDIANTE SC",aplica_kpi=True))
        session.execute(sa.update(ActiveRow.__table__).where(ActiveRow.id==4).values(aplica_kpi=False))
        result=preview_monthly_churn(business_date=TODAY,date_to=END,session=session)
        assert result["counts"]["KPI_CONFLICT"]==3 and result["potential"]==0
        assert result["sources"]["kpi_classification"]["cross_source_conflicts"]==["ESTUDIANTE SC"]
        assert result["kpi_episodes_by_source"]["CROSS_SOURCE_CONFLICT"]=={"CONFLICT":3}


def test_current_kpi_fallback_sqlite():
    check_current_kpi_fallback()


def test_current_kpi_fallback_postgresql():
    import pytest
    url=os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    check_current_kpi_fallback(url)

def check_footer_reconciliation_transaction(url="sqlite:///:memory:"):
    """Real ORM metadata + audit transaction, with isolated synthetic RAW."""
    from hashlib import sha256
    from io import BytesIO
    from types import SimpleNamespace
    from unittest.mock import patch
    import pandas as pd
    from app.models.warehouse import WarehouseAuditLogORM as Audit
    from app.warehouse.services.socios_activos_parser import (
        EXPECTED_SOCIOS_ACTIVOS_COLUMNS, parse_socios_activos_xlsx,
    )
    from app.warehouse.services.socios_activos_repository import _normalize_parsed_snapshot
    from scripts.ops import reconcile_socios_activos_footer as repair

    buffer=BytesIO()
    pd.DataFrame([
        list(EXPECTED_SOCIOS_ACTIVOS_COLUMNS),
        [1,123,"Synthetic",date(2026,11,1),date(2026,12,1),"A","MENSUAL",
         599,date(2026,1,1),686,"6861000001",date(2026,1,1),"Si","a@example.com",987654],
        ["Reporte generado: 30/11/2026"]+[None]*14,
    ]).to_excel(buffer,index=False,header=False)
    raw=buffer.getvalue()
    expected,_=_normalize_parsed_snapshot(parse_socios_activos_xlsx(file_bytes=raw))
    with synthetic_session(url) as session:
        connection=session.connection()
        Audit.__table__.create(connection)
        connection.exec_driver_sql("INSERT INTO users VALUES (1)")
        session.execute(sa.insert(ActiveSnapshot.__table__).values(
            id=1,warehouse_upload_id=1,report_type_key="socios_activos",
            cutoff_date=TODAY,captured_at=NOW,snapshot_kind="daily",is_canonical=True,
            row_count_detected=2,row_count_valid=1,row_count_rejected=1,
            created_at=NOW,updated_at=NOW))
        session.execute(sa.insert(ActiveRow.__table__).values(
            id=1,snapshot_id=1,created_at=NOW,updated_at=NOW,**expected[0]))
        session.flush()
        original_get=session.get
        upload=SimpleNamespace(id=1,file_hash_sha256=sha256(raw).hexdigest())
        def get(model,*args,**kwargs):
            return upload if model is repair.Upload else original_get(model,*args,**kwargs)
        def audit(**kwargs):
            # Supply explicit ID for SQLite BigInteger/Integer PK portability.
            session.add(Audit(id=1,**kwargs))
        doc=SimpleNamespace(report_type_key="socios_activos",cutoff_date=TODAY,file_bytes=raw)
        with patch.object(repair,"db",SimpleNamespace(session=session)), patch.object(
                session,"get",side_effect=get), patch.object(
                repair,"_load_upload_document",return_value=doc), patch.object(
                repair,"log_warehouse_audit",side_effect=audit):
            assert repair.reconcile_snapshot(1)["status"]=="DRY_RUN_READY"
            assert original_get(ActiveSnapshot,1).row_count_rejected==1
            assert session.query(Audit).count()==0
            with session.begin_nested() as savepoint:
                assert repair.reconcile_snapshot(1,apply=True,actor_id=1)["status"]=="RECONCILED"
                session.flush()
                assert original_get(ActiveSnapshot,1).row_count_rejected==0
                assert session.query(Audit).count()==1
                assert original_get(ActiveRow,1).row_hash==expected[0]["row_hash"]
                assert repair.reconcile_snapshot(1,apply=True,actor_id=1)["status"]=="ALREADY_RECONCILED"
                savepoint.rollback()
            assert original_get(ActiveSnapshot,1).row_count_rejected==1
            assert session.query(Audit).count()==0
            assert session.query(ActiveRow).count()==1


def test_footer_reconciliation_transaction_sqlite():
    check_footer_reconciliation_transaction()


def test_footer_reconciliation_transaction_postgresql():
    import pytest
    url=os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    check_footer_reconciliation_transaction(url)

def test_churn_pilot_migration_preserves_legacy_and_enforces_schedule_postgresql(monkeypatch):
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy.exc import IntegrityError
    from migrations.versions import churnseq113026_contact as original, chpilot120326 as migration
    from app.models.marketing import MarketingChurnContactORM as Contact

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as session:
        seed(session)
        conn = session.connection()
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_campaigns (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_recipients (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_campaigns VALUES (101)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_recipients VALUES (201),(202)")
        ops = Operations(MigrationContext.configure(conn))
        monkeypatch.setattr(original,"op",ops)
        monkeypatch.setattr(migration,"op",ops)
        original.upgrade()
        conn.exec_driver_sql("INSERT INTO marketing_churn_contacts (business_date,episode_id,member_id,branch_key,segment,stage,status,campaign_id,recipient_id) VALUES ('2026-11-30',1,'1001','A','A',1,'SUBMITTED',101,201)")
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(sa.text("UPDATE marketing_churn_contacts SET business_date='2026-12-03'"))
        migration.upgrade()
        assert conn.exec_driver_sql("SELECT member_id,status,is_pilot FROM marketing_churn_contacts").one() == ("1001","SUBMITTED",False)
        migration.downgrade()
        assert "is_pilot" not in {c["name"] for c in sa.inspect(conn).get_columns("marketing_churn_contacts")}
        migration.upgrade()
        session.execute(sa.insert(Contact.__table__).values(
            business_date=date(2026,12,3),episode_id=2,member_id="1002",
            branch_key="A",segment="B",stage=1,status="LINKED",campaign_id=101,recipient_id=202,is_pilot=True))
        assert session.query(Contact).count() == 2
        with pytest.raises(IntegrityError), session.begin_nested():
            session.execute(sa.insert(Contact.__table__).values(
                business_date=date(2026,12,3),episode_id=2,member_id="1002",
                branch_key="A",segment="A",stage=1,status="LINKED",campaign_id=101,recipient_id=201,is_pilot=True))
        with pytest.raises(RuntimeError, match="persisted churn pilot"):
            migration.downgrade()


def test_churn_pilot_empty_recovery_postgresql(monkeypatch):
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from migrations.versions import churnseq113026_contact as original, chpilot120326 as migration
    from app.models.warehouse import WarehouseAuditLogORM as Audit
    from app.models.marketing import MarketingChurnContactORM as Contact, MarketingCampaignV2ORM as Campaign
    from app.services.marketing_churn_operational_gates import ChurnSettings, ChurnOperationalBlocked
    from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY
    from app.warehouse.jobs.churn_monthly_iventas_job import _audit, _claim_run, _audit_query, _assert_empty_failed_pilot

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as parent:
        seed(parent)
        conn = parent.connection()
        conn.exec_driver_sql("INSERT INTO users VALUES (47)")
        Audit.__table__.create(conn)
        # Real JSON and name predicates, isolated minimal FK target tables.
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_campaigns (id BIGINT PRIMARY KEY, name VARCHAR(255), audience_definition_json JSON)")
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_recipients (id BIGINT PRIMARY KEY)")
        ops = Operations(MigrationContext.configure(conn))
        monkeypatch.setattr(original,"op",ops)
        monkeypatch.setattr(migration,"op",ops)
        original.upgrade()
        migration.upgrade()
        day = date(2026,12,3)
        settings = ChurnSettings("SEND",date(2026,12,7),47,("A",),{"A1":1},120,CADENCE_LAST_MONDAY,598,175,(177,))
        sources = {"pilot_limit":598,"current_active_snapshot_id":175,"fresh_expired_snapshot_ids":[177]}
        with Session(bind=conn, join_transaction_mode="create_savepoint") as active:
            old = _claim_run(active,settings,day,sources)
            assert old
            assert _claim_run(active,settings,day,sources) is None
            with pytest.raises(ChurnOperationalBlocked,match="PILOT_RETRY_EVIDENCE_INVALID"):
                _claim_run(active,settings,day,sources,retry_empty_run_id=old)
            active.rollback()
            _audit(active,settings,day,"COHORT",start_run_id=old,
                   cohort={"branch":"A","stage":"A1","recipients":1,"status":"REVIEW_REQUIRED","reason":"IntegrityError"})
            _audit(active,settings,day,"QUEUE_PHASE_FINISHED",start_run_id=old,sources=sources,
                   counts={"cohorts":1},cohort_status_counts={"REVIEW_REQUIRED":1})
            active.execute(sa.text("INSERT INTO marketing_campaign_v2_campaigns (id,name) VALUES (101,'RECUPERACION CHURN - 2026-12-03 - A - A1')"))
            active.commit()
            with pytest.raises(ChurnOperationalBlocked,match="PILOT_RETRY_CAMPAIGNS_EXIST"):
                _claim_run(active,settings,day,sources,retry_empty_run_id=old)
            active.rollback()
            active.execute(sa.text("DELETE FROM marketing_campaign_v2_campaigns WHERE id=101"))
            active.commit()
            new = _claim_run(active,settings,day,sources,retry_empty_run_id=old)
            assert new != old
            assert active.get(Audit,new).details["recovered_from_run_id"] == old
            assert active.get(Audit,old).details["status"] == "STARTED"
            with pytest.raises(ChurnOperationalBlocked,match="PILOT_RETRY_EVIDENCE_INVALID"):
                _claim_run(active,settings,day,sources,retry_empty_run_id=old)
            active.rollback()


def test_churn_recovery_transfers_reservations_atomically_postgresql():
    """Test real weekly uniqueness and rollback of a recovered audience."""
    import pytest
    from types import SimpleNamespace as NS
    from app.models.marketing import MarketingChurnContactORM as Contact
    from app.services.marketing_churn_recovery import _transfer_reservations
    from app.services.marketing_churn_eligibility import ChurnCandidate
    from app.services.marketing_churn_weekly_plan import PlannedContact

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    with synthetic_session(url) as session:
        seed(session)
        conn = session.connection()
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_campaigns (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE marketing_campaign_v2_recipients (id BIGINT PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_campaigns VALUES (101),(102)")
        conn.exec_driver_sql("INSERT INTO marketing_campaign_v2_recipients VALUES (201),(202),(301)")
        Contact.__table__.create(conn)
        for ident, member, recipient, segment in [(1, "1001", 201, "A"), (2, "1002", 202, "B")]:
            session.execute(sa.insert(Contact.__table__).values(
                id=ident, business_date=TODAY, episode_id=ident,
                member_id=member, branch_key="A", segment=segment, stage=1,
                status="LINKED", campaign_id=101, recipient_id=recipient, is_pilot=False))
        c, excluded = session.get(Contact, 1), session.get(Contact, 2)
        planned = PlannedContact(ChurnCandidate(1, "1001", "A", "A"), 1)
        row = NS(id=301, member_id="1001", phone_mx10="6861000001")
        recovered = NS(id=102, recipients=[row])
        args = dict(selected=[(c, planned)], excluded=[(excluded, "NO_LONGER_ELIGIBLE")],
                    expected_rows={"1001": (planned, row.phone_mx10)}, recovered=recovered)
        savepoint = session.begin_nested()
        assert _transfer_reservations(**args)[0]["original_recipient_id"] == 201
        session.flush()
        assert session.query(Contact).count() == 2
        assert (c.campaign_id, c.recipient_id, excluded.status) == (102, 301, "NOT_SENT")
        savepoint.rollback()
        session.refresh(c)
        session.refresh(excluded)
        assert (c.campaign_id, c.recipient_id, excluded.status) == (101, 201, "LINKED")
        _transfer_reservations(**args)
        session.flush()
        assert session.query(Contact).filter(Contact.campaign_id == 102).count() == 1
        assert session.query(Contact).filter(Contact.campaign_id == 101).count() == 1
