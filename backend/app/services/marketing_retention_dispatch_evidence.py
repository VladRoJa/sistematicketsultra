"""Same-day attendance evidence; no partial-day history writes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.services.marketing_retention_preview_service import TIJUANA, RetentionPreviewBlocked

ATTENDANCE_MAX_AGE = timedelta(minutes=15)

# Canonical Track branch IDs. Gasca reports branch-local wall-clock times,
# while the shared historical parser labels them America/Tijuana.
# Keep the conversion specific to the same-day retention validator.
# IDs 23-26 follow canonicalization a7d4e2c91f63.
_BRANCH_TIMEZONES = {
    **dict.fromkeys((1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13), "America/Tijuana"),
    6: "America/Hermosillo",
    **dict.fromkeys((14, 15, 16, 20), "America/Mazatlan"),
    19: "America/Chihuahua",
    **dict.fromkeys((17, 18, 24, 26), "America/Monterrey"),
    **dict.fromkeys((21, 22, 23, 25), "America/Mexico_City"),
}


def _entry_in_utc(visit, branch_id):
    zone_name = _BRANCH_TIMEZONES.get(branch_id)
    if zone_name is None:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_BRANCH_TIMEZONE_UNKNOWN")
    if visit.entered_at_utc.tzinfo is None or visit.entered_at_utc.utcoffset() is None:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
    # Recover the civil timestamp from the parser's Tijuana interpretation.
    wall_clock = visit.entered_at_utc.astimezone(TIJUANA).replace(tzinfo=None)
    if wall_clock.date() != visit.business_date:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
    zone = ZoneInfo(zone_name)
    possible = set()
    for fold in (0, 1):
        utc = wall_clock.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if utc.astimezone(zone).replace(tzinfo=None) == wall_clock:
            possible.add(utc)
    if not possible:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
    # For an ambiguous clock during a DST rollback, use the later instant
    # to avoid admitting a possibly future record.
    return max(possible)



def fresh(value, now, age):
    return (value.tzinfo is not None and value.utcoffset() is not None
            and value.astimezone(TIJUANA).date() == now.astimezone(TIJUANA).date()
            and timedelta(0) <= now - value <= age)


def evaluate_attendance_capture(parsed, *, day, captured_at, source_sha256, scope, session):
    """Positive visits only; ambiguous/missing coverage cannot certify absence.

    PIN matches are conservatively global across branches. The source is
    partial-day, and completeness is not a provider guarantee.
    """
    from app.routine_control.pipeline.branch_resolver import resolve_gasca_branch_id
    if (not parsed.visits or parsed.rejections
            or parsed.source_rows != len(parsed.visits)):
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_INVALID")
    pins, covered, resolved = set(), set(), {}
    for visit in parsed.visits:
        if visit.business_date != day:
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
        # Corporate/staff attendance is not evidence of a member visit.
        # Do not require a Track branch or branch timezone for these rows.
        if visit.attendance_type != "SOCIO":
            continue
        key = visit.source_branch_name
        if key not in resolved:
            resolved[key] = resolve_gasca_branch_id(key, session=session)
        branch_id = resolved[key]
        if branch_id is None:
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_IDENTITY_UNVERIFIED")
        if _entry_in_utc(visit, branch_id) > captured_at + timedelta(minutes=15):
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
        pin = str(visit.member_pin or "").strip()
        if not pin:
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_IDENTITY_UNVERIFIED")
        covered.add(int(branch_id))
        pins.add(pin)
    # Keep all observed member PINs, including visits away from the home
    # branch. Only scoped branches with positive evidence can dispatch.
    allowed = set(scope.allowed_branch_ids)
    covered &= allowed
    omitted = allowed - covered
    if not covered:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_BRANCH_COVERAGE_MISSING")
    return frozenset(pins), {
        "business_date": day.isoformat(), "capture_started_at": captured_at.isoformat(),
        "source_sha256": source_sha256, "source_rows": parsed.source_rows,
        "covered_branch_ids": sorted(covered), "omitted_branch_ids": sorted(omitted),
        "coverage_status": "PARTIAL" if omitted else "COMPLETE",
        "coverage_policy": "OBSERVED_MEMBER_BRANCHES_V1",
        "observed_pins": len(pins),
        "coverage_kind": "PARTIAL_DAY_REPORT_OBSERVED_BRANCHES_NOT_PROVIDER_CERTIFIED",
        "entry_time_basis": "GASCA_BRANCH_LOCAL_IANA_V1",
    }


def capture_attendance(*, day, scope, session):
    # Import lazily: no browser launch during module loading or worker claims.
    from app.sports_analysis.attendance_capture_service import _captured_report, _resolve_config
    from app.sports_analysis.attendance_parser import parse_attendance_excel, file_sha256
    at = datetime.now(timezone.utc)
    if at.astimezone(TIJUANA).date() != day:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
    with _captured_report(business_date=day, max_retries=1, config=_resolve_config()) as path:
        parsed = parse_attendance_excel(path, business_date=day)
        pins, evidence = evaluate_attendance_capture(
            parsed, day=day, captured_at=at, source_sha256=file_sha256(path),
            scope=scope, session=session,
        )
    if not fresh(at, datetime.now(timezone.utc), ATTENDANCE_MAX_AGE):
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_STALE")
    return pins, evidence
