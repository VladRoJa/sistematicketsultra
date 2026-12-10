"""Read-only operational preview for Tuesday courtesy/tour conversion.
No campaign creation, authorization, dispatch or inferred consent.
"""
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
import os
from zoneinfo import ZoneInfo
from sqlalchemy import text
from app.extensions import db
from app.models.user_model import UserORM
from app.models.warehouse import (
    VentaTotalSnapshotRowORM as SaleRow,
    SociosActivosSnapshotRowORM as ActiveRow,
    WarehouseAuditLogORM as Audit,
    TrackBranchCatalogORM,
    VentasNuevosSociosDetalleSnapshotRowORM as NewSaleRow,
)
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_usd_pricing_service import USD_PER_DELIVERED
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_phone import normalize_phone, normalize_member_phone
from app.services.marketing_campaign_v2_dispatch_branch_service import CampaignV2DispatchBranchResolver
from app.services.marketing_pass_conversion_authorization import authorization_policy, FILE_POLICY
from app.services.marketing_sales_funnel_service import (
    _select_venta_total_snapshot, _select_new_sales_detail_snapshot,
    _load_branch_alias_map, _load_new_sales, _normalize_text, _parse_row_date,
    _to_decimal, _month_end, CANCELLED_STATUS_TERMS, ELIGIBLE_VISIT_DESCRIPTIONS,
)
from app.warehouse.services.socios_activos_snapshot_resolver import (
    resolve_latest_canonical_socios_activos_snapshot,
)
from app.services.marketing_pass_conversion_history import JOB_KEY, load_history
from app.services.marketing_pass_conversion_policy import Visit, Purchase, select_candidates

TZ=ZoneInfo("America/Tijuana")

def month_starts(first, last):
    month=first.replace(day=1)
    while month<=last:
        yield month
        month=_month_end(month)+timedelta(days=1)

def _require_actor(actor):
    access=resolve_marketing_access(db.session.get(UserORM,actor))
    if not (access.is_global and access.can_manage_campaigns and access.can_preflight_campaigns):
        raise ValueError("PASS_CONVERSION_ACTOR_UNAUTHORIZED")

def load_sources(*,start,cutoff,session):
    catalog=session.query(TrackBranchCatalogORM).filter(
        TrackBranchCatalogORM.is_track_active.is_(True),
        TrackBranchCatalogORM.sucursal_id.isnot(None)).all()
    targets={int(t.sucursal_id):t.sucursal_canon for t in catalog}
    if len(targets)!=len(catalog):
        raise ValueError("PASS_CONVERSION_BRANCH_SCOPE_AMBIGUOUS")
    if not targets or len(set(targets.values()))!=len(targets):
        raise ValueError("PASS_CONVERSION_BRANCH_SCOPE_INVALID")
    aliases=_load_branch_alias_map()
    if set(targets)-set(aliases.values()):
        raise ValueError("PASS_CONVERSION_BRANCH_ALIASES_MISSING")
    visits,purchases,sources=[],[],[]
    invalid_visits=0
    missing_sale_phones=0
    for month in month_starts(start,cutoff):
        required=min(_month_end(month),cutoff)
        venta=_select_venta_total_snapshot(month)
        nuevos=_select_new_sales_detail_snapshot(month)
        if (not venta or not nuevos or venta.business_date<required
                or nuevos.date_from!=month or nuevos.date_to<required):
            raise ValueError("PASS_CONVERSION_MONTH_SOURCE_MISSING")
        rows=session.query(SaleRow).filter(SaleRow.snapshot_id==venta.id).all()
        if not rows or len(rows)!=venta.row_count_valid or venta.row_count_rejected:
            raise ValueError("PASS_CONVERSION_VENTA_ROWS_INCOMPLETE")
        covered={aliases.get(_normalize_text(r.sucursal)) for r in rows}
        if set(targets)-covered:
            raise ValueError("PASS_CONVERSION_VENTA_BRANCH_COVERAGE_MISSING")
        for r in rows:
            if (_normalize_text(r.descripcion) not in ELIGIBLE_VISIT_DESCRIPTIONS
                or any(x in _normalize_text(r.estatus) for x in CANCELLED_STATUS_TERMS)
                or _to_decimal(r.total)!=0):
                continue
            day=_parse_row_date(r.fecha)
            if day.replace(day=1)!=month or not start<=day<=cutoff:
                continue
            branch=aliases.get(_normalize_text(r.sucursal))
            if branch is None:
                raise ValueError("PASS_CONVERSION_VISIT_BRANCH_UNKNOWN")
            phone=normalize_phone(r.telefono)
            if phone is None:
                invalid_visits+=1
                continue
            visits.append(Visit(phone,targets.get(branch,"OUT_OF_SCOPE"),day))
        sales=_load_new_sales(snapshot=nuevos,venta_total_rows=rows,month_start=month,
                             branch_ids=tuple(set(aliases.values()))).sales
        if (nuevos.row_count_rejected or session.query(NewSaleRow).filter(
                NewSaleRow.snapshot_id==nuevos.id).count()!=nuevos.row_count_valid):
            raise ValueError("PASS_CONVERSION_NEW_SALE_ROWS_REJECTED")
        for sale in sales:
            if not start<=sale.sale_date<=cutoff:
                continue
            if sale.phone:
                purchases.append(Purchase(sale.phone,sale.sale_date))
            else:
                missing_sale_phones+=1
        sources.append({"month":month.isoformat(),"venta_snapshot":int(venta.id),
                        "new_sales_snapshot":int(nuevos.id),
                        "venta_cutoff":venta.business_date.isoformat(),
                        "new_sales_cutoff":nuevos.date_to.isoformat()})
    snap=resolve_latest_canonical_socios_activos_snapshot(minimum_cutoff_date=cutoff,session=session)
    if snap is None or snap.cutoff_date<cutoff or snap.row_count_valid<=0 or snap.row_count_rejected:
        raise ValueError("PASS_CONVERSION_ACTIVE_SOURCE_MISSING")
    active=set()
    count=0
    active_branches=set()
    resolver=CampaignV2DispatchBranchResolver(session=session)
    for lada,phone,branch in session.query(ActiveRow.lada_raw,ActiveRow.telefono_raw,ActiveRow.sucursal_raw).filter(
        ActiveRow.snapshot_id==snap.id).yield_per(5000):
        count+=1
        resolved=resolver.resolve(branch)
        if resolved is not None:
            active_branches.add(resolved.sucursal_id)
        p=normalize_member_phone(lada=lada,telefono=phone)
        if p:
            active.add(p)
        if direct:=normalize_phone(phone):
            active.add(direct)
    if set(targets)-active_branches:
        raise ValueError("PASS_CONVERSION_ACTIVE_BRANCH_COVERAGE_MISSING")
    if count!=snap.row_count_valid:
        raise ValueError("PASS_CONVERSION_ACTIVE_ROWS_INCOMPLETE")
    return dict(visits=visits,purchases=purchases,active=active,branches=set(targets.values()),
                sources=sources,active_snapshot=int(snap.id),active_cutoff=snap.cutoff_date.isoformat(),
                invalid_visits=invalid_visits,missing_sale_phones=missing_sale_phones)

def record_block(*,now,mode,reason):
    """Record safe aggregate blocker codes, not exception text or source rows."""
    import re
    day=now.astimezone(TZ).date()
    try:
        actor=int(os.environ["PASS_CONVERSION_OPERATOR_ID"])
        _require_actor(actor)
    except Exception:
        return
    code=reason if isinstance(reason,str) and re.fullmatch(r"PASS_CONVERSION_[A-Z0-9_]+",reason) else "PASS_CONVERSION_ATTEMPT_BLOCKED"
    session=db.session
    data=dict(job_key=JOB_KEY,source="reports_scheduler",mode=mode,
              business_date=day.isoformat(),status="BLOCKED",reason=code)
    prior=session.query(Audit).filter(Audit.action=="PASS_CONVERSION_BLOCKED",
        Audit.details["job_key"].as_string()==JOB_KEY,
        Audit.details["business_date"].as_string()==day.isoformat(),
        Audit.details["mode"].as_string()==mode).order_by(Audit.id.desc()).first()
    if not prior or prior.details!=data:
        session.add(Audit(action="PASS_CONVERSION_BLOCKED",performed_by_user_id=actor,details=data))
        session.commit()
    else:
        session.rollback()

def run_preview(*,now):
    if os.getenv("PASS_CONVERSION_IVENTAS_MODE","OFF").strip().upper()!="PREVIEW":
        return {"status":"OFF","provider_requests":0}
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("PASS_CONVERSION_CLOCK_INVALID")
    day=now.astimezone(TZ).date()
    if day.weekday()!=1:
        return {"status":"NOT_DUE","provider_requests":0}
    start=date.fromisoformat(os.environ["PASS_CONVERSION_HISTORY_START"])
    actor=int(os.environ["PASS_CONVERSION_OPERATOR_ID"])
    if start.day!=1 or start>=day or actor<=0:
        raise ValueError("PASS_CONVERSION_CONFIG_INVALID")
    _require_actor(actor)
    session=db.session
    if session.get_bind().dialect.name!="postgresql":
        raise ValueError("PASS_CONVERSION_REQUIRES_POSTGRESQL")
    # Separate per-day preview lock; no provider call or dispatch authority.
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                    {"key":f"{JOB_KEY}:{day.isoformat()}"})
    prior=session.query(Audit).filter(Audit.action=="JOB_COMPLETED",
        Audit.details["job_key"].as_string()==JOB_KEY,
        Audit.details["business_date"].as_string()==day.isoformat(),
        Audit.details["mode"].as_string()=="PREVIEW").first()
    if prior:
        audit_id=int(prior.id)
        session.rollback()
        return {"status":"ALREADY_OBSERVED","audit_id":audit_id,"provider_requests":0}
    loaded=load_sources(start=start,cutoff=day-timedelta(days=1),session=session)
    phones={v.phone for v in loaded["visits"]}
    blocked=get_blacklisted_phones(phones=list(phones),session=session) if phones else set()
    history=load_history(session=session)
    # With no authoritative file, estimate potential only. No consent is
    # inferred, no recipient list is persisted, and PREVIEW cannot send.
    authorization_file=os.getenv("PASS_CONVERSION_AUTHORIZATION_FILE","").strip()
    policy=os.getenv("PASS_CONVERSION_CONTACT_POLICY",FILE_POLICY).strip()
    verified=False
    if authorization_file or policy!=FILE_POLICY:
        authorized,_,policy=authorization_policy(day)
        verified=policy==FILE_POLICY
        if authorized is None:
            authorized=phones
    else:
        authorized=phones
        policy="POTENTIAL_ONLY"
    selection=select_candidates(run_day=day,visits=loaded["visits"],
        purchases=loaded["purchases"],active_phones=loaded["active"],
        blacklisted_phones=blocked,authorized_phones=authorized,contacts=history,
        allowed_branches=loaded["branches"],sources_complete=True,history_complete=True)
    count=len(selection.candidates)
    summary=dict(source="reports_scheduler",job_key=JOB_KEY,status="completed",mode="PREVIEW",
        business_date=day.isoformat(),cutoff_date=selection.cutoff.isoformat(),
        first_tuesday=selection.first_tuesday,history_start=start.isoformat(),
        source_snapshots=loaded["sources"],active_snapshot=loaded["active_snapshot"],
        active_cutoff=loaded["active_cutoff"],invalid_visits=loaded["invalid_visits"],
        missing_sale_phones=loaded["missing_sale_phones"],potential_recipients=count,
        branch_counts=dict(Counter(c.branch for c in selection.candidates)),
        excluded=selection.excluded,estimated_maximum_usd=str(Decimal(count)*USD_PER_DELIVERED),
        contact_policy=policy,individual_consent_verified=verified,send_authorized=False,provider_requests=0,
        history_scope="SUITE_CAMPAIGN_V2_ONLY")
    record=Audit(action="JOB_COMPLETED",performed_by_user_id=actor,details=summary)
    session.add(record)
    session.flush()
    audit_id=int(record.id)
    session.commit()
    return {"status":"PREVIEW_COMPLETED","audit_id":audit_id,"potential_recipients":count,
            "provider_requests":0,"send_authorized":False}
