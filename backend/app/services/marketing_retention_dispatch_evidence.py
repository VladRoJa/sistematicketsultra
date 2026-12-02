"""External consent and same-day attendance evidence, never a blanket opt-in.

Consent file is a protected export from an explicitly configured authoritative
source. Its provenance must be confirmed by the business before enabling SEND.
This code validates identity, channel, purpose, timestamp and latest state;
it does not manufacture consent from a valid number or a membership.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

from app.services.marketing_phone import normalize_phone
from app.services.marketing_retention_preview_service import TIJUANA, RetentionPreviewBlocked

CONSENT_MAX_AGE = timedelta(minutes=120)
ATTENDANCE_MAX_AGE = timedelta(minutes=15)


def _aware(value):
    try:
        at = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise RetentionPreviewBlocked("CONSENT_TIMESTAMP_INVALID") from None
    if at.tzinfo is None or at.utcoffset() is None:
        raise RetentionPreviewBlocked("CONSENT_TIMESTAMP_INVALID")
    return at


def fresh(value, now, age):
    return (value.tzinfo is not None and value.utcoffset() is not None
            and value.astimezone(TIJUANA).date() == now.astimezone(TIJUANA).date()
            and timedelta(0) <= now - value <= age)


@dataclass(frozen=True)
class ConsentEvidence:
    source: str
    digest: str
    observed_at: datetime
    granted: frozenset

    def permits(self, member_id, phone):
        return (str(member_id).strip(), normalize_phone(phone)) in self.granted

    def summary(self):
        return {"source": self.source, "sha256": self.digest,
                "observed_at": self.observed_at.isoformat()}


def parse_consent(raw: bytes, *, source: str, now: datetime):
    def unique_pairs(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError("duplicate key")
            obj[k] = v
        return obj
    try:
        document = json.loads(raw, object_pairs_hook=unique_pairs)
    except (ValueError, UnicodeError):
        raise RetentionPreviewBlocked("CONSENT_EXPORT_INVALID") from None
    if (not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 1
            or document.get("source") != source or not source
            or document.get("channel") != "WHATSAPP"
            or document.get("purpose") != "MARKETING"
            or not isinstance(document.get("records"), list)):
        raise RetentionPreviewBlocked("CONSENT_EXPORT_INVALID")
    observed = _aware(document.get("observed_at"))
    if not fresh(observed, now, CONSENT_MAX_AGE):
        raise RetentionPreviewBlocked("CONSENT_EXPORT_STALE")
    seen, granted = set(), set()
    for record in document["records"]:
        if not isinstance(record, dict):
            raise RetentionPreviewBlocked("CONSENT_RECORD_INVALID")
        ident = record.get("member_id")
        phone = record.get("phone")
        ref = record.get("evidence_ref")
        status = record.get("status")
        changed = _aware(record.get("status_at"))
        if (not isinstance(ident, str) or not ident.strip() or ident != ident.strip()
                or len(ident) > 64 or not isinstance(phone, str)
                or normalize_phone(phone) != phone or not phone
                or not isinstance(status, str) or status not in {"GRANTED", "REVOKED"}
                or not isinstance(ref, str) or not ref.strip() or len(ref) > 255
                or changed > observed or changed > now or (ident, phone) in seen):
            raise RetentionPreviewBlocked("CONSENT_RECORD_INVALID_OR_DUPLICATE")
        seen.add((ident, phone))
        if status == "GRANTED":
            granted.add((ident, phone))
    return ConsentEvidence(source, sha256(raw).hexdigest(), observed, frozenset(granted))


def load_consent(*, now):
    source = os.getenv("RETENTION_IVENTAS_CONSENT_SOURCE", "").strip()
    path = os.getenv("RETENTION_IVENTAS_CONSENT_FILE", "").strip()
    if not source or not path:
        raise RetentionPreviewBlocked("CONSENT_SOURCE_NOT_CONFIGURED")
    try:
        file = Path(path)
        if not file.is_absolute() or not file.is_file() or file.stat().st_size > 64 * 1024 * 1024:
            raise OSError()
        raw = file.read_bytes()
    except OSError:
        raise RetentionPreviewBlocked("CONSENT_EXPORT_UNAVAILABLE") from None
    return parse_consent(raw, source=source, now=now)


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
