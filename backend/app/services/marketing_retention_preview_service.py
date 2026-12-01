"""Retention PREVIEW only. No campaign creation, provider access or queue calls."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.extensions import db
from app.models.attendance import WarehouseAttendanceRunORM as AttendanceRun, WarehouseAttendanceVisitORM as Visit
from app.models.marketing import (
    MarketingRetentionPreviewRunORM as Run,
    MarketingRetentionPreviewMemberORM as Member,
)
from app.models.user_model import UserORM
from app.models.warehouse import SociosActivosSnapshotORM as ActiveSnapshot, SociosActivosSnapshotRowORM as ActiveRow
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_phone import normalize_phone
from app.sports_analysis.attendance_access import resolve_sports_analysis_scope
from app.sports_analysis import attendance_base_health_service as health

TIJUANA = ZoneInfo("America/Tijuana")
HORIZONS = (7, 15, 30)
RULE_VERSION = "retention-1-3-14-30-v1"


class RetentionPreviewBlocked(ValueError):
    """Safe operational reason, without member information."""


def is_detection_cutoff(day: date) -> bool:
    return day.day == 15 or (day + timedelta(days=1)).month != day.month


def _require_scope(actor_id: int):
    user = db.session.get(UserORM, actor_id)
    try:
        marketing = resolve_marketing_access(user)
        scope = resolve_sports_analysis_scope(user)
    except Exception:
        raise RetentionPreviewBlocked("ACTOR_UNAUTHORIZED") from None
    if not (marketing.is_global and marketing.can_manage_campaigns and marketing.can_preflight_campaigns
            and scope.is_global and scope.allowed_branch_ids):
        raise RetentionPreviewBlocked("ACTOR_UNAUTHORIZED")
    return scope


def _exact_snapshot(cutoff: date):
    snap = db.session.query(ActiveSnapshot).filter(
        ActiveSnapshot.report_type_key == "socios_activos",
        ActiveSnapshot.snapshot_kind == "daily",
        ActiveSnapshot.is_canonical.is_(True),
        ActiveSnapshot.cutoff_date == cutoff,
    ).order_by(ActiveSnapshot.captured_at.desc(), ActiveSnapshot.id.desc()).first()
    if snap is None or snap.row_count_valid <= 0:
        raise RetentionPreviewBlocked(f"ACTIVE_SNAPSHOT_MISSING {cutoff}")
    rows = db.session.query(ActiveRow).filter(ActiveRow.snapshot_id == snap.id).all()
    if len(rows) != snap.row_count_valid:
        raise RetentionPreviewBlocked("ACTIVE_SNAPSHOT_ROW_COUNT_MISMATCH")
    return snap, rows


def _coverage(start: date, end: date, branch_ids: tuple[int, ...]) -> dict:
    # A success record proves ingestion, not a provider-certified complete report.
    runs = db.session.query(AttendanceRun).filter(
        AttendanceRun.business_date.between(start, end),
        AttendanceRun.status == "SUCCESS",
    ).order_by(AttendanceRun.business_date, AttendanceRun.id.desc()).all()
    latest = {}
    for run in runs:
        latest.setdefault(run.business_date, run)
    missing = [(start + timedelta(days=i)).isoformat()
               for i in range((end - start).days + 1)
               if start + timedelta(days=i) not in latest]
    if missing:
        raise RetentionPreviewBlocked("ATTENDANCE_DAYS_MISSING " + ",".join(missing))
    covered = {int(row[0]) for row in db.session.query(Visit.sucursal_id).filter(
        Visit.business_date.between(start, end), Visit.sucursal_id.in_(branch_ids),
        Visit.attendance_type == "SOCIO",
    ).distinct().all()}
    absent = sorted(set(branch_ids) - covered)
    if absent:
        raise RetentionPreviewBlocked("ATTENDANCE_BRANCHES_MISSING " + ",".join(map(str, absent)))
    return {
        "attendance_run_ids": [int(latest[d].id) for d in sorted(latest)],
        "attendance_rejected_rows": sum(int(v.rejected_rows) for v in latest.values()),
        "covered_branch_ids": sorted(covered),
        "coverage_kind": "SUCCESS_PER_DAY_AND_VISITS_PER_BRANCH_IN_WINDOW_NOT_CERTIFIED_DAILY_BRANCH_COMPLETENESS",
    }


def _row_index(rows):
    by_member = defaultdict(list)
    by_phone = defaultdict(set)
    for row in rows:
        member_id = str(row.id_socio or "").strip()
        if member_id:
            by_member[member_id].append(row)
        phone = normalize_phone(row.telefono_digits)
        if phone:
            by_phone[phone].add(member_id)
    return by_member, by_phone


def _exclusion(member, cutoff, by_member, by_phone, blacklist):
    matches = by_member.get(member.id_socio, ())
    if len(matches) != 1:
        return "NOT_IN_EXACT_SNAPSHOT" if not matches else "AMBIGUOUS_MEMBER"
    row = matches[0]
    if (not row.aplica_kpi or row.fecha_vencimiento_date < cutoff
            or str(row.pin or "").strip() != member.pin or member.snapshot_date != cutoff
            or not row.fecha_ingreso_local or row.fecha_ingreso_local.date() != member.member_since):
        return "ACTIVE_IDENTITY_UNVERIFIED"
    phone = normalize_phone(row.telefono_digits)
    if not phone or not str(row.nombre or "").strip():
        return "INVALID_CONTACT"
    if phone != normalize_phone(member.phone):
        return "CONTACT_CHANGED"
    if len(by_phone[phone]) != 1:
        return "SHARED_PHONE"
    if phone in blacklist:
        return "BLACKLISTED"
    return None


def _evaluate(cutoff: date, scope):
    start = cutoff - timedelta(days=health.RETENTION_WINDOW_DAYS - 1)
    snapshot, active_rows = _exact_snapshot(cutoff)
    coverage = _coverage(start, cutoff, scope.allowed_branch_ids)
    state, branches = health._build_state(
        scope, date_from=start, date_to=cutoff, branch_id=None,
        region_key=None, include_historical_visits=False,
    )
    if set(branches) != set(scope.allowed_branch_ids) or cutoff not in state.snapshot_dates:
        raise RetentionPreviewBlocked("DETECTION_SCOPE_OR_SNAPSHOT_INCOMPLETE")
    if not state.total_visits_checked or not state.resolved_visits:
        raise RetentionPreviewBlocked("IDENTITY_SOURCE_UNAVAILABLE")
    by_member, by_phone = _row_index(active_rows)
    # Require every configured branch to have members in the exact cutoff.
    exact_branches = {m.branch_id for m in state.eligible_members.values()
                      if m.snapshot_date == cutoff and m.id_socio in by_member}
    if set(branches) - exact_branches:
        raise RetentionPreviewBlocked("ACTIVE_BRANCH_COVERAGE_MISSING")
    candidates = [m for m in state.eligible_members.values()
                  if health._retention_status(state, m, cutoff) == "RETENTION_CANDIDATE"]
    blacklist = get_blacklisted_phones(phones=[m.phone for m in candidates], session=db.session)
    entries = []
    for member in sorted(candidates, key=lambda m: m.id_socio):
        stats = state.member_visit_stats[member.id_socio]
        entries.append(dict(member_id=member.id_socio, branch_id=member.branch_id,
                            visit_count=stats.visit_count, last_visit_date=stats.last_visit_date,
                            exclusion=_exclusion(member, cutoff, by_member, by_phone, blacklist)))
    # Detect a canonical-source change while the expensive query was executing.
    current, _ = _exact_snapshot(cutoff)
    if current.id != snapshot.id or _coverage(start, cutoff, scope.allowed_branch_ids) != coverage:
        raise RetentionPreviewBlocked("SOURCE_CHANGED_RETRY")
    counts = Counter(row["exclusion"] or "POTENTIAL" for row in entries)
    grouped = defaultdict(Counter)
    for row in entries:
        grouped[row["branch_id"]][row["exclusion"] or "POTENTIAL"] += 1
    evidence = {
        "rule_version": RULE_VERSION, "date_from": start.isoformat(), "cutoff_date": cutoff.isoformat(),
        "active_snapshot_id": int(snapshot.id),
        "active_snapshot_captured_at": snapshot.captured_at.isoformat(),
        "active_snapshot_rejected_rows": int(snapshot.row_count_rejected),
        **coverage, "visits_checked": state.total_visits_checked,
        "visits_resolved": state.resolved_visits, "branch_ids": sorted(branches),
        "candidate_count": len(entries), "counts": dict(counts),
        "by_branch": {str(k): dict(v) for k,v in sorted(grouped.items())},
        "consent_verified": False, "template_verified": False,
        "live_revalidation_performed": False, "cooldown_verified": False,
        "provider_requests": 0, "send_authorized": False,
    }
    return evidence, entries


def _lock(cutoff):
    if db.session.get_bind().dialect.name != "postgresql":
        raise RetentionPreviewBlocked("POSTGRES_REQUIRED")
    db.session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                       {"key": f"retention-preview:{cutoff.isoformat()}"})


def _closed_cutoff(cutoff: date, now: datetime):
    if now.tzinfo is None or now.utcoffset() is None or cutoff >= now.astimezone(TIJUANA).date():
        raise RetentionPreviewBlocked("CUTOFF_NOT_CLOSED")


def preview_retention(*, cutoff: date, actor_id: int, persist: bool = False, now: datetime | None = None) -> dict:
    at = now or datetime.now(timezone.utc)
    _closed_cutoff(cutoff, at)
    if not is_detection_cutoff(cutoff):
        raise RetentionPreviewBlocked("NOT_SCHEDULED_CUTOFF")
    scope = _require_scope(actor_id)
    if persist:
        _lock(cutoff)
        existing = db.session.query(Run).filter_by(cutoff_date=cutoff).first()
        if existing:
            if set(existing.evidence["branch_ids"]) != set(scope.allowed_branch_ids):
                raise RetentionPreviewBlocked("FROZEN_SCOPE_MISMATCH")
            result = {**existing.evidence, "run_id": int(existing.id), "status": "ALREADY_OBSERVED"}
            db.session.rollback()
            return result
    evidence, entries = _evaluate(cutoff, scope)
    if not persist:
        return {**evidence, "status": "PREVIEW_READ_ONLY"}
    run = Run(cutoff_date=cutoff, actor_id=actor_id, evidence=evidence, followups={})
    db.session.add(run)
    db.session.flush()
    run_id = int(run.id)
    db.session.add_all([Member(run_id=run_id, followups={}, **entry) for entry in entries])
    db.session.commit()
    return {**evidence, "run_id": run_id, "status": "PREVIEW_COMPLETED"}


def _followup_status(member_id, current_ids, stats):
    if member_id not in current_ids:
        return "OUTSIDE_EXACT_ACTIVE_BASE"
    if not stats or not stats.visit_count:
        return "NO_RETURN_RECORDED"
    if stats.visit_count <= 3:
        return "RETURN_1_3"
    return "RETURN_4_PLUS"


def evaluate_followup(*, cutoff: date, horizon: int, actor_id: int, now: datetime | None = None) -> dict:
    if horizon not in HORIZONS:
        raise RetentionPreviewBlocked("INVALID_HORIZON")
    end = cutoff + timedelta(days=horizon)
    _closed_cutoff(end, now or datetime.now(timezone.utc))
    scope = _require_scope(actor_id)
    _lock(cutoff)
    run = db.session.query(Run).filter_by(cutoff_date=cutoff).first()
    if run is None:
        raise RetentionPreviewBlocked("PREVIEW_COHORT_MISSING")
    if set(run.evidence["branch_ids"]) != set(scope.allowed_branch_ids):
        raise RetentionPreviewBlocked("FROZEN_SCOPE_MISMATCH")
    key = str(horizon)
    if key in run.followups:
        result = {**run.followups[key], "status": "ALREADY_OBSERVED"}
        db.session.rollback()
        return result
    start = cutoff + timedelta(days=1)
    snapshot, rows = _exact_snapshot(end)
    coverage = _coverage(start, end, scope.allowed_branch_ids)
    eligible, _, dates = health._load_eligible_members(
        scope.allowed_branch_ids, date_from=end, date_to=end,
    )
    by_member, _ = _row_index(rows)
    if end not in dates:
        raise RetentionPreviewBlocked("FOLLOWUP_SNAPSHOT_UNAVAILABLE")
    current_ids = {
        m.id_socio for m in eligible.values()
        if health._member_is_active_on(m, end) and m.snapshot_date == end
        and any(r.aplica_kpi and r.fecha_vencimiento_date >= end for r in by_member.get(m.id_socio, ()))
    }
    stats, checked, resolved = health._load_member_visit_stats(
        scope.allowed_branch_ids, date_from=start, date_to=end,
    )
    if not checked or not resolved:
        raise RetentionPreviewBlocked("FOLLOWUP_IDENTITY_SOURCE_UNAVAILABLE")
    members = db.session.query(Member).filter_by(run_id=run.id).all()
    if len(members) != run.evidence["candidate_count"]:
        raise RetentionPreviewBlocked("FROZEN_COHORT_COUNT_MISMATCH")
    counts = Counter()
    returned = 0
    for m in members:
        visit = stats.get(m.member_id)
        status = _followup_status(m.member_id, current_ids, visit)
        counts[status] += 1
        returned += bool(visit and visit.visit_count)
        m.followups = {**m.followups, key: {
            "status": status, "visits": visit.visit_count if visit else 0,
            "last_visit_date": visit.last_visit_date.isoformat() if visit else None,
        }}
    latest, _ = _exact_snapshot(end)
    if latest.id != snapshot.id or _coverage(start, end, scope.allowed_branch_ids) != coverage:
        raise RetentionPreviewBlocked("SOURCE_CHANGED_RETRY")
    result = {"run_id": int(run.id), "cutoff_date": cutoff.isoformat(), "evaluation_date": end.isoformat(),
              "horizon": horizon, "active_snapshot_id": int(snapshot.id), **coverage,
              "visits_checked": checked, "visits_resolved": resolved, "counts": dict(counts),
              "total": len(members), "members_with_post_detection_visit": returned,
              "cohort_type": "PREVIEW_NOT_CONTACTED", "provider_requests": 0, "send_authorized": False}
    run.followups = {**run.followups, key: result}
    db.session.commit()
    return {**result, "status": "FOLLOWUP_COMPLETED"}
