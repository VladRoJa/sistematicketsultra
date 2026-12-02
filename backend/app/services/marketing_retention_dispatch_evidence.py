"""Same-day attendance evidence; no partial-day history writes."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.marketing_retention_preview_service import TIJUANA, RetentionPreviewBlocked

ATTENDANCE_MAX_AGE = timedelta(minutes=15)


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
        if visit.business_date != day or visit.entered_at_utc > captured_at + timedelta(minutes=15):
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_DATE_INVALID")
        if visit.attendance_type != "SOCIO":
            continue
        key = visit.source_branch_name
        if key not in resolved:
            resolved[key] = resolve_gasca_branch_id(key, session=session)
        branch_id = resolved[key]
        pin = str(visit.member_pin or "").strip()
        if branch_id is None or not pin:
            raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_IDENTITY_UNVERIFIED")
        covered.add(int(branch_id))
        pins.add(pin)
    if set(scope.allowed_branch_ids) - covered:
        raise RetentionPreviewBlocked("SAME_DAY_ATTENDANCE_BRANCH_COVERAGE_MISSING")
    return frozenset(pins), {
        "business_date": day.isoformat(), "capture_started_at": captured_at.isoformat(),
        "source_sha256": source_sha256, "source_rows": parsed.source_rows,
        "covered_branch_ids": sorted(covered), "observed_pins": len(pins),
        "coverage_kind": "PARTIAL_DAY_REPORT_OBSERVED_BRANCHES_NOT_PROVIDER_CERTIFIED",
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
