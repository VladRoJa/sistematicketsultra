"""Governed retention preparation and final worker admission.

No direct provider HTTP, no public endpoint, no legacy/manual retry. A run
mandate binds the exact preflight audience, existing opt-out policy and partial-day
attendance capture. Every claim rechecks sources and contact history.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os

from types import SimpleNamespace
from flask import current_app
from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Child,
    MarketingCampaignV2GovernedExecutionORM as Execution,
    MarketingRetentionPreviewRunORM as Run,
    MarketingRetentionPreviewMemberORM as Member,
)
from app.models.warehouse import (
    WarehouseAuditLogORM as Audit,
    SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
)
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.user_model import UserORM
from app.services import marketing_retention_preview_service as retention
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_contact_gate_service import acquire_campaign_v2_contact_gate
from app.services.marketing_campaign_v2_dispatch_branch_service import (
    CampaignV2DispatchBranchResolver, resolve_frozen_recipient_branch,
)
from app.services.marketing_campaign_v2_excel_import_service import freeze_excel_campaign
from app.services.marketing_campaign_v2_cobranza_send_service import enqueue_verified_campaign
from app.services.marketing_campaign_v2_usd_pricing_service import (
    USD_RATE_VERSION, calculate_delivered_cost_usd,
)
from app.services.marketing_campaign_v2_background_worker_service import FLAGS
from app.services.marketing_phone import normalize_phone
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_retention_campaign_plan import (
    campaign_plan, _scope, _inspect_templates, expected_fingerprint, MAX_AGE_MINUTES,
)
from app.services.marketing_retention_operational_preview import _budget
from app.services.marketing_retention_contact_history import load_history, classify_campaign
from app.services.marketing_retention_sequence import (
    JOB_KEY, CAMPAIGN_PREFIX, TEMPLATE_NAMES, next_contact, DISPATCH_MANDATE_ACTION,
)
from app.services.marketing_retention_dispatch_evidence import (
    ATTENDANCE_MAX_AGE, capture_attendance, fresh,
)

ACTION = DISPATCH_MANDATE_ACTION
VERSION = "RETENTION_DISPATCH_V1"
CONTACT_POLICY = "EXISTING_CORPORATE_AUTHORIZATION_SUITE_BLACKLIST_V1"
Blocked = retention.RetentionPreviewBlocked
TIJUANA = retention.TIJUANA


def _require_actor(actor):
    scope = _scope(actor)
    if not resolve_marketing_access(db.session.get(UserORM, actor)).can_send_campaigns:
        raise Blocked("RETENTION_ACTOR_SEND_UNAUTHORIZED")
    return scope


def _window(cutoff, now):
    if (now.tzinfo is None or now.utcoffset() is None or
            not retention.is_detection_cutoff(cutoff) or
            not 1 <= (now.astimezone(TIJUANA).date() - cutoff).days <= 2):
        raise Blocked("RETENTION_DISPATCH_WINDOW_CLOSED")
    return now.astimezone(TIJUANA).date()


def _require_send_settings(cutoff, actor, now):
    _window(cutoff, now)
    if (os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper() != "SEND"
            or os.getenv("RETENTION_IVENTAS_DISPATCH_ENABLED", "false").strip().lower() != "true"):
        raise Blocked("RETENTION_SEND_SWITCH_OFF")
    try:
        start = date.fromisoformat(os.environ["RETENTION_IVENTAS_START_CUTOFF"])
        configured = int(os.environ["RETENTION_IVENTAS_OPERATOR_ID"])
    except (ValueError, KeyError):
        raise Blocked("RETENTION_SEND_CONFIG_INVALID") from None
    if not retention.is_detection_cutoff(start) or cutoff < start or configured != actor:
        raise Blocked("RETENTION_SEND_CONFIG_INVALID")
    if not all(current_app.config.get(f) is True for f in FLAGS):
        raise Blocked("CAMPAIGN_V2_SWITCHES_OFF")
    budget, error = _budget()
    if error:
        raise Blocked(error)
    return budget


def _text(v):
    return str(v if v is not None else "").strip()


def _active_identity(row):
    return (_text(row.id_socio), normalize_phone(row.telefono_digits), _text(row.pin),
            _text(row.nombre), _text(row.tarifa), _text(row.fecha_vencimiento_date))


def _frozen_identity(row):
    return (_text(row.member_id), normalize_phone(row.phone_mx10), _text(row.member_pin),
            _text(row.member_name), _text(row.tarifa_raw), _text(row.fecha_vencimiento_date))


def _identity_hash(identities):
    rows = list(identities)
    if (not rows or any(not r[0] or not r[1] or not r[2] or not r[3] or not r[5] for r in rows)
            or len({r[0] for r in rows}) != len(rows)
            or len({r[1] for r in rows}) != len(rows)):
        raise Blocked("RETENTION_AUDIENCE_IDENTITY_INVALID")
    return sha256(json.dumps(sorted(rows), ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _assert_not_blacklisted(*, phones, session):
    """Re-read the authoritative Suite opt-out list; never infer individual consent."""
    if get_blacklisted_phones(phones=phones, session=session):
        raise Blocked("RETENTION_BLACKLIST_CHANGED")


def _group_spec(report, items):
    return {
        "branch_id": int(report["branch_id"]), "branch": report["branch"],
        "stage": int(report["stage"]), "template_id": int(report["template_id"]),
        "template_name": report["template_name"], "channel": report["outbound_channel_id"],
        "template_fingerprint": expected_fingerprint(report["stage"]),
        "campaign_name": report["campaign_name"], "recipients": len(items),
        "audience_sha256": _identity_hash(_active_identity(row) for row, _ in items),
        "import_fingerprint": report["preview_fingerprint"],
    }


def _budget_contract(data, limit):
    potential = data.get("potential_recipients")
    groups = data.get("groups")
    if (type(potential) is not int or potential <= 0 or not isinstance(groups, list) or not groups
            or any(type(g.get("recipients")) is not int or g["recipients"] <= 0 for g in groups)
            or sum(g["recipients"] for g in groups) > potential
            or len({(g["branch_id"], g["stage"]) for g in groups}) != len(groups)
            or data.get("rate_version") != USD_RATE_VERSION
            or data.get("budget_limit_usd") != format(limit, ".4f")
            or data.get("maximum_estimated_usd") != calculate_delivered_cost_usd(billed_deliveries=potential)
            or Decimal(data["maximum_estimated_usd"]) > limit):
        raise Blocked("RETENTION_RUN_BUDGET_MISMATCH")


def _snapshot_meta(day, session):
    snap = session.query(ActiveSnapshot).filter(
        ActiveSnapshot.report_type_key == "socios_activos",
        ActiveSnapshot.snapshot_kind == "daily",
        ActiveSnapshot.is_canonical.is_(True),
        ActiveSnapshot.cutoff_date == day,
    ).order_by(ActiveSnapshot.captured_at.desc(), ActiveSnapshot.id.desc()).first()
    if snap is None or snap.row_count_valid <= 0:
        raise Blocked("RETENTION_ACTIVE_SNAPSHOT_MISSING")
    return snap


def _covered_dispatch_branches(attendance, scope, groups=()):
    """Validate a complete partition of the authorized scope; never widen it."""
    allowed = set(scope.allowed_branch_ids)
    covered = attendance.get("covered_branch_ids")
    omitted = attendance.get("omitted_branch_ids")
    if (attendance.get("coverage_policy") != "OBSERVED_MEMBER_BRANCHES_V1"
            or not isinstance(covered, list) or not isinstance(omitted, list)
            or any(type(b) is not int for b in covered + omitted)
            or not covered or len(set(covered)) != len(covered)
            or len(set(omitted)) != len(omitted)
            or set(covered) & set(omitted)
            or set(covered) | set(omitted) != allowed
            or attendance.get("coverage_status") != ("PARTIAL" if omitted else "COMPLETE")):
        raise Blocked("RETENTION_ATTENDANCE_COVERAGE_INVALID")
    if any(type(g.get("branch_id")) is not int or g["branch_id"] not in covered for g in groups):
        raise Blocked("RETENTION_BRANCH_WITHOUT_SAME_DAY_COVERAGE")
    return frozenset(covered)


def _sources_current(*, cutoff, run, data, scope, now, session):
    day = _window(cutoff, now)
    sources = data["sources"]
    if (run.cutoff_date != cutoff or run.evidence.get("rule_version") != retention.RULE_VERSION
            or set(run.evidence["branch_ids"]) != set(scope.allowed_branch_ids)
            or data["scope"] != sorted(scope.allowed_branch_ids)
            or data["business_date"] != day.isoformat()):
        raise Blocked("RETENTION_RUN_SOURCE_MISMATCH")
    if sources["closed_attendance_date"] != (day - timedelta(days=1)).isoformat():
        raise Blocked("RETENTION_CLOSED_SOURCE_CHANGED")
    closed = day - timedelta(days=1)
    original = _snapshot_meta(cutoff, session)
    if original.id != run.evidence["active_snapshot_id"]:
        raise Blocked("RETENTION_FROZEN_SOURCE_CHANGED")
    closed_snapshot = _snapshot_meta(closed, session)
    coverage = retention._coverage(
        closed - timedelta(days=retention.health.RETENTION_WINDOW_DAYS - 1),
        closed, scope.allowed_branch_ids,
    )
    if (closed_snapshot.id != sources["closed_active_snapshot_id"]
            or coverage["attendance_run_ids"] != sources["closed_attendance_run_ids"]):
        raise Blocked("RETENTION_CLOSED_SOURCE_CHANGED")
    current = _snapshot_meta(day, session)
    if (current.id != sources["current_active_snapshot_id"]
            or current.captured_at != datetime.fromisoformat(sources["current_active_captured_at"])
            or not fresh(current.captured_at, now, timedelta(minutes=MAX_AGE_MINUTES))):
        raise Blocked("RETENTION_CURRENT_SOURCE_CHANGED_OR_STALE")
    attendance = data["attendance"]
    _covered_dispatch_branches(attendance, scope, data["groups"])
    if (attendance["business_date"] != day.isoformat()
            or not attendance["source_sha256"]
            or not fresh(datetime.fromisoformat(attendance["capture_started_at"]), now, ATTENDANCE_MAX_AGE)):
        raise Blocked("RETENTION_SAME_DAY_ATTENDANCE_STALE")
    return current


def _fresh_contacts(*, recipients, spec, run, data, scope, now, session, exclude_campaign_id=None):
    from app.services.marketing_contract_pause_shared import current_marketing_pause, assert_current_members
    assert_current_members(evidence=current_marketing_pause(session=session, now=now),
                           member_ids=(r.member_id for r in recipients))
    snapshot = _sources_current(cutoff=run.cutoff_date, run=run, data=data, scope=scope, now=now, session=session)
    # Current canonical snapshots are immutable. Re-read all phone identities
    # cheaply, and only load full rows for the exact frozen recipients.
    identities = session.query(ActiveRow.id_socio, ActiveRow.telefono_digits).filter(
        ActiveRow.snapshot_id == snapshot.id).all()
    if len(identities) != snapshot.row_count_valid:
        raise Blocked("RETENTION_CURRENT_SOURCE_ROW_COUNT_MISMATCH")
    by_member, current_phones = retention._row_index(identities)
    rows = session.query(ActiveRow).filter(
        ActiveRow.snapshot_id == snapshot.id,
        ActiveRow.id_socio.in_([r.member_id for r in recipients]),
    ).all()
    _assert_not_blacklisted(phones=[r.phone_mx10 for r in recipients], session=session)
    current, _ = retention._row_index(rows)
    frozen = session.query(Member).filter(Member.run_id == run.id,
        Member.member_id.in_([r.member_id for r in recipients])).all()
    frozen_by_id = {m.member_id:m for m in frozen}
    resolver = CampaignV2DispatchBranchResolver(session=session)
    history_by_member, history_by_phone = defaultdict(list), defaultdict(list)
    for event in load_history(session=session, exclude_campaign_id=exclude_campaign_id):
        history_by_member[event.member_id].append(event)
        history_by_phone[event.phone].append(event)
    if (len(recipients) != spec["recipients"]
            or _identity_hash(_frozen_identity(r) for r in recipients) != spec["audience_sha256"]):
        raise Blocked("RETENTION_FROZEN_AUDIENCE_MISMATCH")
    day = now.astimezone(TIJUANA).date()
    for recipient in recipients:
        ident, phone, *_ = _frozen_identity(recipient)
        member = frozen_by_id.get(ident)
        matches = current.get(ident, ())
        if (member is None or member.exclusion is not None or member.branch_id != spec["branch_id"]
                or len(matches) != 1 or len(by_member.get(ident, ())) != 1
                or current_phones.get(phone, set()) != {ident}):
            raise Blocked("RETENTION_CONTACT_REVALIDATION_FAILED")
        row = matches[0]
        branch = resolver.resolve(row.sucursal_raw)
        recipient_branch = resolve_frozen_recipient_branch(recipient, session=session, resolver=resolver)
        if (branch is None or branch.sucursal_id != spec["branch_id"] or branch.sucursal_canon != spec["branch"]
                or recipient_branch is None or recipient_branch.sucursal_id != spec["branch_id"]
                or not row.aplica_kpi or row.fecha_vencimiento_date < day
                or not row.fecha_ingreso_local or (day - row.fecha_ingreso_local.date()).days < 30
                or _active_identity(row) != _frozen_identity(recipient)):
            raise Blocked("RETENTION_CONTACT_REVALIDATION_FAILED")
        relevant = set(history_by_member[ident]) | set(history_by_phone[phone])
        if next_contact(member_id=ident, phone=phone, history=relevant, now=now).stage != spec["stage"]:
            raise Blocked("RETENTION_COOLDOWN_OR_ROTATION_CHANGED")
    # The governed preflight independently checks current blacklist, variable
    # values and quota. Require the exact catalog fingerprint and sender too.
    template, routes, _, _ = _inspect_templates(SimpleNamespace(allowed_branch_ids=(spec["branch_id"],)), spec["stage"])
    route = routes.get(spec["branch_id"], {})
    if (template is None or template.id != spec["template_id"]
            or template.template_name != spec["template_name"]
            or expected_fingerprint(spec["stage"]) != spec["template_fingerprint"]
            or route.get("status") != "CATALOG_APPROVED_PRECHECK_ONLY"
            or route.get("branch") != spec["branch"] or route.get("outbound_channel_id") != spec["channel"]):
        raise Blocked("RETENTION_TEMPLATE_OR_CHANNEL_CHANGED")


def verify_retention_worker_claim(*, campaign, child, actor_id, now, session):
    """Only called by the common outbound gate after real background claim."""
    meta = (campaign.audience_definition_json or {}).get("source_metadata") or {}
    try:
        cutoff = date.fromisoformat(meta["retention_cutoff"])
    except (KeyError, ValueError, TypeError):
        raise Blocked("RETENTION_MANDATE_MISSING") from None
    limit = _require_send_settings(cutoff, actor_id, now)
    scope = _require_actor(actor_id)
    mandate_id = meta.get("retention_mandate_id")
    mandate = session.get(Audit, mandate_id) if type(mandate_id) is int and mandate_id > 0 else None
    data = mandate.details if mandate is not None else {}
    if (mandate is None or mandate.action != ACTION or mandate.performed_by_user_id != actor_id
            or not isinstance(data, dict) or data.get("version") != VERSION
            or data.get("status") != "AUTHORIZED_PREPARATION" or data.get("job_key") != JOB_KEY
            or data.get("contact_policy") != CONTACT_POLICY
            or data.get("mode") != "SEND" or data.get("cutoff_date") != cutoff.isoformat()
            or data.get("business_date") != now.astimezone(TIJUANA).date().isoformat()
            or meta.get("automation_job") != JOB_KEY or campaign.source != "EXCEL_IMPORT"
            or campaign.created_by_user_id != actor_id or child.campaign_v2_id != campaign.id):
        raise Blocked("RETENTION_MANDATE_INVALID")
    _budget_contract(data, limit)
    _covered_dispatch_branches(data["attendance"], scope, data["groups"])
    matching = [g for g in data["groups"] if g["campaign_name"] == campaign.name]
    if len(matching) != 1:
        raise Blocked("RETENTION_MANDATE_GROUP_MISSING")
    spec = matching[0]
    if (meta.get("retention_group") != spec or meta.get("retention_run_id") != data["run_id"]
            or (campaign.audience_definition_json.get("preview") or {}).get("fingerprint") != spec["import_fingerprint"]
            or meta.get("template_id_at_freeze") != spec["template_id"]
            or meta.get("template_name_at_freeze") != spec["template_name"]
            or campaign.name != f"{CAMPAIGN_PREFIX}{cutoff.isoformat()} - {spec['branch']} - {spec['stage']}"
            or child.template_id != spec["template_id"] or child.template_name != spec["template_name"]
            or child.sucursal_canon != spec["branch"] or child.provider != "IVENTAS"
            or child.provider_channel_id != spec["channel"] or child.recipient_count != spec["recipients"]):
        raise Blocked("RETENTION_CHILD_MANDATE_MISMATCH")
    # Exactly one materialized campaign can represent a mandate group; even
    # an accidentally duplicated frozen campaign blocks both, never resends.
    siblings = session.query(Campaign.id).filter(Campaign.name == campaign.name).all()
    if len(siblings) != 1 or siblings[0][0] != campaign.id:
        raise Blocked("RETENTION_DUPLICATE_CAMPAIGN")
    run = session.get(Run, data["run_id"])
    if run is None:
        raise Blocked("RETENTION_COHORT_MISSING")
    recipients = session.query(Recipient).filter_by(campaign_id=campaign.id).all()
    from app.services.marketing_campaign_v2_contact_gate_service import _claim_phones
    if set(_claim_phones(child)) != {r.phone_mx10 for r in recipients}:
        raise Blocked("RETENTION_CHILD_AUDIENCE_MISMATCH")
    _fresh_contacts(recipients=recipients, spec=spec, run=run, data=data, scope=scope,
                    now=now, session=session, exclude_campaign_id=campaign.id)
    # Must still be fresh after DB/catalog checks, not just when claim began.
    checked = datetime.now(timezone.utc)
    if _require_send_settings(cutoff, actor_id, checked) != limit:
        raise Blocked("RETENTION_RUN_BUDGET_MISMATCH")
    _sources_current(cutoff=cutoff, run=run, data=data, scope=scope, now=checked, session=session)
    checked = datetime.now(timezone.utc)
    if (not fresh(datetime.fromisoformat(data["attendance"]["capture_started_at"]), checked, ATTENDANCE_MAX_AGE)
            or _window(cutoff, checked) != now.astimezone(TIJUANA).date()):
        raise Blocked("RETENTION_SAME_DAY_ATTENDANCE_STALE")
    jobs = session.query(Job).filter_by(campaign_v2_id=campaign.id, status="RUNNING").all()
    if (len(jobs) != 1 or jobs[0].current_child_id != child.id or jobs[0].operator_user_id != actor_id
            or not jobs[0].worker_lease_until or jobs[0].worker_lease_until <= checked):
        raise Blocked("RETENTION_WORKER_LEASE_EXPIRED")
    execution = session.get(Execution, jobs[0].execution_id)
    if execution is None or execution.status != "AUTHORIZED" or execution.expires_at <= checked:
        raise Blocked("RETENTION_EXECUTION_EXPIRED")
    # Last opt-out check under the shared contact admission lock before SUBMITTING.
    _assert_not_blacklisted(phones=[r.phone_mx10 for r in recipients], session=session)


def _prior_mandate(session, cutoff):
    return session.query(Audit).filter(
        Audit.action == ACTION, Audit.details["cutoff_date"].as_string() == cutoff.isoformat(),
    ).order_by(Audit.id).first()


def _freeze_group(*, spec, args, mandate_id, data, actor, cutoff, session):
    # Shared contact lock precedes the freeze. The worker checks again before
    # SUBMITTING. Importer callback and metadata commit atomically.
    acquire_campaign_v2_contact_gate(session)
    def link(active, campaign):
        if (len(campaign.recipients) != spec["recipients"]
                or _identity_hash(_frozen_identity(r) for r in campaign.recipients) != spec["audience_sha256"]):
            raise Blocked("RETENTION_FROZEN_AUDIENCE_MISMATCH")
        run = active.get(Run, data["run_id"])
        if run is None:
            raise Blocked("RETENTION_COHORT_MISSING")
        scope = _require_actor(actor)
        _fresh_contacts(recipients=campaign.recipients, spec=spec, run=run, data=data, scope=scope,
                        now=datetime.now(timezone.utc), session=active, exclude_campaign_id=campaign.id)
    return freeze_excel_campaign(
        **args, expected_preview_fingerprint=spec["import_fingerprint"], created_by_user_id=actor,
        source_metadata_extra={"automation_job": JOB_KEY, "retention_cutoff": cutoff.isoformat(),
            "business_date": data["business_date"], "retention_mandate_id": mandate_id,
            "retention_run_id": data["run_id"], "retention_group": spec},
        before_commit=link,
    )


def run_dispatch(*, cutoff, actor, execute=False):
    """Explicit source-verified PREVIEW or governed queue preparation.
    Actual SEND requires separate environment authorization; no provider HTTP.
    """
    at = datetime.now(timezone.utc)
    day = _window(cutoff, at)
    scope = _require_actor(actor)
    session = db.session
    limit = _require_send_settings(cutoff, actor, at) if execute else _budget()[0]
    if execute and (prior := _prior_mandate(session, cutoff)) is not None:
        return {"status": "MANDATE_ALREADY_EXISTS_REVIEW", "mandate_id": prior.id,
                "provider_requests": 0, "new_send_authorized": False}
    if execute:
        # Existing Gasca refresh, only if today's exact snapshot is missing or
        # stale. Do not loosen freshness, and do not overwrite closed days.
        try:
            snap = _snapshot_meta(day, session)
            refresh = not fresh(snap.captured_at, at, timedelta(minutes=MAX_AGE_MINUTES))
        except Blocked:
            refresh = True
        session.rollback()
        if refresh:
            from app.warehouse.services.socios_activos_sync_service import sync_socios_activos_daily
            sync_socios_activos_daily(business_date=day, requested_by="retention_dispatch")
            session.remove()
        at = datetime.now(timezone.utc)
        if _window(cutoff, at) != day or not fresh(_snapshot_meta(day, session).captured_at,
                                                    at, timedelta(minutes=MAX_AGE_MINUTES)):
            raise Blocked("RETENTION_CURRENT_SOURCE_CHANGED_OR_STALE")
    # Release the transaction before a potentially long report download.
    session.rollback()
    pins, attendance = capture_attendance(day=day, scope=scope, session=session)
    session.rollback()
    at = datetime.now(timezone.utc)
    if _window(cutoff, at) != day or not fresh(
            datetime.fromisoformat(attendance["capture_started_at"]), at, ATTENDANCE_MAX_AGE):
        raise Blocked("RETENTION_SAME_DAY_ATTENDANCE_STALE")
    covered = _covered_dispatch_branches(attendance, scope)
    from app.services.marketing_contract_pause_shared import refresh_marketing_pause
    from app.services.marketing_contract_pause_preview import pause_decision
    pause_evidence = refresh_marketing_pause(day=day, session=session)
    omitted_counts = Counter()
    collected = []
    def filter_contact(row, branch_id):
        if pause_evidence is not None:
            decision = pause_decision(row.id_socio, pause_evidence.member_ids)
            if decision != "NOT_REPORTED":
                return decision
        if branch_id not in covered:
            omitted_counts[branch_id] += 1
            return "SAME_DAY_ATTENDANCE_BRANCH_COVERAGE_MISSING"
        if str(row.pin or "").strip() in pins:
            return "SAME_DAY_VISIT_OBSERVED"
        return None
    def collect(report, args, items):
        collected.append((report, args, items))
    plan = campaign_plan(cutoff=cutoff, actor_id=actor, live=True, operational=True,
                         now=at, _contact_filter=filter_contact, _collect=collect)
    summary = plan["operational"]
    entries = [(_group_spec(r, items), args, items) for r, args, items in collected
               if r.get("operational_status") == "TECHNICAL_PREVIEW_MATCH"]
    _covered_dispatch_branches(attendance, scope, [g for g, _, _ in entries])
    # Omitted branches are visible even when no candidate reaches the filter.
    omitted_results = [
        {"branch_id": b, "status": "SAME_DAY_ATTENDANCE_BRANCH_COVERAGE_MISSING",
         "operational_status": "OMITTED_NO_SAME_DAY_COVERAGE",
         "excluded_recipients": omitted_counts[b], "potential_recipients": 0}
        for b in attendance["omitted_branch_ids"]
    ]
    result = {"status": "DISPATCH_SOURCE_PREVIEW", "run_id": plan["run_id"],
              "cutoff_date": cutoff.isoformat(), "business_date": day.isoformat(),
              "candidate_count": plan["candidate_count"], "potential_recipients": plan["potential_recipients"],
              "excluded": plan["excluded"], "sources": plan["current_sources"],
              "contact_policy": CONTACT_POLICY, "individual_consent_verified": False,
              "attendance_capture": attendance,
              "omitted_branches": omitted_results,
              "groups": len(entries), "technical_preview_recipients": sum(g["recipients"] for g, _, _ in entries),
              "branch_results": [
                  {k:r[k] for k in ("branch_id", "branch", "stage", "template_id", "status",
                                   "operational_status", "potential_recipients", "maximum_estimated_usd", "capacity")
                   if k in r} for r in plan["branches"]
              ] + omitted_results,
              "maximum_estimated_usd": summary["maximum_potential_estimated_usd"],
              "budget_status": summary["budget_status"],
              "campaigns_created": 0, "jobs_enqueued": 0, "provider_requests": 0,
              "send_authorized": False}
    preview_checked_at = datetime.now(timezone.utc)
    if not fresh(datetime.fromisoformat(attendance["capture_started_at"]), preview_checked_at, ATTENDANCE_MAX_AGE):
        raise Blocked("RETENTION_SOURCE_CHANGED_OR_STALE_DURING_PREVIEW")
    _assert_not_blacklisted(phones=[normalize_phone(row.telefono_digits) for _, _, items in entries for row, _ in items], session=session)
    result["blacklist_rechecked"] = True
    if not execute:
        return result
    if summary["budget_status"] != "BUDGET_WITHIN_LIMIT" or not entries:
        return {**result, "status": "DISPATCH_PREPARATION_BLOCKED"}
    # Serialize this cutoff before committing a single durable mandate. A
    # crash afterwards requires review; no automatic re-freeze or resend.
    retention._lock(cutoff)
    prior = _prior_mandate(session, cutoff)
    if prior is not None:
        return {**result, "status": "MANDATE_ALREADY_EXISTS_REVIEW", "mandate_id": prior.id,
                "new_send_authorized": False}
    data = {"version": VERSION, "status": "AUTHORIZED_PREPARATION", "mode": "SEND",
            "job_key": JOB_KEY, "run_id": plan["run_id"], "cutoff_date": cutoff.isoformat(),
            "business_date": day.isoformat(), "scope": sorted(scope.allowed_branch_ids),
            "sources": plan["current_sources"], "contact_policy": CONTACT_POLICY,
            "individual_consent_verified": False, "attendance": attendance,
            "omitted_branches": omitted_results,
            "held_groups": [
                {k: r[k] for k in ("branch_id", "branch", "stage", "potential_recipients",
                                  "status", "operational_status") if k in r}
                for r in plan["branches"] if r.get("operational_status") != "TECHNICAL_PREVIEW_MATCH"
            ],
            "potential_recipients": plan["potential_recipients"],
            "groups": [g for g, _, _ in entries], "rate_version": USD_RATE_VERSION,
            "budget_limit_usd": format(limit, ".4f"), "maximum_estimated_usd": result["maximum_estimated_usd"]}
    now = datetime.now(timezone.utc)
    if _require_send_settings(cutoff, actor, now) != limit:
        raise Blocked("RETENTION_SEND_SETTINGS_CHANGED")
    _assert_not_blacklisted(phones=[normalize_phone(row.telefono_digits) for _, _, items in entries for row, _ in items], session=session)
    _budget_contract(data, limit)
    run = session.get(Run, data["run_id"])
    if run is None:
        raise Blocked("RETENTION_COHORT_MISSING")
    _sources_current(cutoff=cutoff, run=run, data=data, scope=scope, now=now, session=session)
    mandate = Audit(action=ACTION, performed_by_user_id=actor, details=data)
    session.add(mandate)
    session.flush()
    mandate_id = int(mandate.id)
    session.commit()
    outcomes = []
    for spec, args, items in entries:
        item = {"branch": spec["branch"], "stage": spec["stage"], "recipients": spec["recipients"]}
        try:
            _require_send_settings(cutoff, actor, datetime.now(timezone.utc))
            frozen = _freeze_group(spec=spec, args=args, mandate_id=mandate_id, data=data,
                                   actor=actor, cutoff=cutoff, session=session)
            campaign_id = frozen["campaign_id"]
            item["campaign_id"] = campaign_id
            result["campaigns_created"] += 1
            campaign = session.get(Campaign, campaign_id)
            queued = enqueue_verified_campaign(
                campaign=campaign, campaign_id=campaign_id, actor_user_id=actor,
                allowed_sucursal_keys=[spec["branch"]], session=session,
                expected_branch=spec["branch"],
                expected_phones={normalize_phone(r.telefono_digits) for r, _ in items},
            )
            item.update(status=queued["status"], job_id=queued["job_id"])
            result["jobs_enqueued"] += 1
        except Exception as exc:
            session.rollback()
            item.update(status="REVIEW_REQUIRED", reason=str(exc) if isinstance(exc, Blocked) else type(exc).__name__)
        outcomes.append(item)
    return {**result, "status": "DISPATCH_QUEUE_PHASE_FINISHED", "mandate_id": mandate_id,
            "outcomes": outcomes, "send_authorized": bool(result["jobs_enqueued"])}


def observe_dispatch(*, cutoff, actor):
    """Read persisted V2 provider evidence; do not query or retry provider."""
    _require_actor(actor)
    session = db.session
    mandate = _prior_mandate(session, cutoff)
    if mandate is None:
        return {"status": "NO_DISPATCH_MANDATE", "provider_requests": 0}
    campaigns = session.query(Campaign).filter(
        Campaign.audience_definition_json["source_metadata"]["retention_mandate_id"].as_integer() == mandate.id,
    ).all()
    groups = []
    for campaign in campaigns:
        recipients = session.query(Recipient).filter_by(campaign_id=campaign.id).all()
        children = session.query(Child).filter_by(campaign_v2_id=campaign.id).all()
        events = classify_campaign(campaign, recipients, children)
        jobs = session.query(Job).filter_by(campaign_v2_id=campaign.id).all()
        groups.append({"campaign_id": campaign.id, "name": campaign.name,
                       "recipients": len(recipients), "contact_evidence": dict(Counter(e.status for e in events)),
                       "jobs": [{"id": j.id, "status": j.status, "reason": j.stop_reason_code} for j in jobs],
                       "children": [{"id": c.id, "status": c.status,
                           "provider_campaign_id": c.provider_campaign_id} for c in children]})
    return {"status": "DISPATCH_EVIDENCE_READ_ONLY", "mandate_id": mandate.id,
            "expected_groups": len(mandate.details["groups"]), "campaigns": groups,
            "omitted_branches": mandate.details.get("omitted_branches", []),
            "provider_requests": 0, "auto_retry": False}
