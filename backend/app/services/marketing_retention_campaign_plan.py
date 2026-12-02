"""Retention Campaign V2 planning. Never freezes, queues or sends a campaign."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import csv
from hashlib import sha256
import io
import json

from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2TemplateORM as Template,
    MarketingRetentionPreviewRunORM as Run,
    MarketingRetentionPreviewMemberORM as Member,
)
from app.models.warehouse import TrackBranchCatalogORM
from app.models.user_model import UserORM
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_dispatch_branch_service import CampaignV2DispatchBranchResolver
from app.services.marketing_campaign_v2_dispatch_config_service import (
    resolve_dispatch_channel_binding, MarketingCampaignV2DispatchConfigError,
)
from app.services.marketing_campaign_v2_channel_routing_service import (
    resolve_configured_outbound_binding, CampaignV2SenderRoutingConflict,
)
from app.services.marketing_campaign_v2_excel_import_service import (
    preview_excel_campaign, rehearse_excel_dispatch, ExcelCampaignImportValidationError,
)
from app.services.marketing_campaign_v2_template_upload_service import validate_template, upload_targets
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_phone import normalize_phone
from app.services import marketing_retention_preview_service as retention

from app.services.marketing_retention_sequence import (
    TEMPLATE_NAMES, MESSAGES, CAMPAIGN_PREFIX, next_contact,
)
from app.services.marketing_retention_contact_history import load_history

NAME = TEMPLATE_NAMES[1]
PURPOSE = "ACTIVE_MEMBERS"
MESSAGE = MESSAGES[1]
VARIABLES = {"1": "first_name", "2": "branch"}
MAX_AGE_MINUTES = 120


def template_payload(stage=1):
    message = MESSAGES[stage]
    def field(example):
        start = message.index(example)
        return {"start": len(message[:start].encode("utf-16-le")) // 2,
                "end": len(message[:start + len(example)].encode("utf-16-le")) // 2}
    return {
        "name": TEMPLATE_NAMES[stage], "message": message, "category": "MARKETING",
        "fields": [field("Ana"), field("Mexicali Centro")], "buttons": [],
        "catalog": {"purpose": PURPOSE, "sources": list(VARIABLES.values()), "file_url": ""},
    }


def expected_fingerprint(stage=1):
    checked = validate_template(template_payload(stage))
    material = {k: checked[k] for k in ("name", "message", "category", "fields", "buttons")}
    material.update(variables=checked["catalog"]["variables"], file_url="", image_sha256=None)
    # Same canonical material as create_upload; no hand-entered provider identifier.
    return sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _scope(actor_id):
    scope = retention._require_scope(actor_id)
    access = resolve_marketing_access(db.session.get(UserORM, actor_id))
    if not access.can_manage_dispatch_config:
        raise retention.RetentionPreviewBlocked("ACTOR_TEMPLATE_CONFIG_UNAUTHORIZED")
    return scope


def _template_status(template, channel, stage=1):
    if template is None:
        return "TEMPLATE_NOT_UPLOADED"
    if not template.is_active:
        return "TEMPLATE_INACTIVE"
    if (template.template_name != TEMPLATE_NAMES[stage] or template.upload_fingerprint != expected_fingerprint(stage)
            or dict(template.variables_json or {}) != VARIABLES
            or PURPOSE not in (template.purposes_json or ())
            or (template.metadata_json or {}).get("file_url")):
        return "TEMPLATE_CONTENT_MISMATCH"
    if str(channel) not in set(map(str, template.compatible_channel_ids_json or ())):
        return "CHANNEL_APPROVAL_NOT_VERIFIED"
    return "CATALOG_APPROVED_PRECHECK_ONLY"


def _inspect_templates(scope, stage=1):
    session = db.session
    template = session.query(Template).filter_by(provider="IVENTAS", template_name=TEMPLATE_NAMES[stage]).one_or_none()
    catalog = session.query(TrackBranchCatalogORM).filter(
        TrackBranchCatalogORM.sucursal_id.in_(scope.allowed_branch_ids),
        TrackBranchCatalogORM.is_track_active.is_(True),
    ).all()
    by_branch = defaultdict(list)
    for row in catalog:
        by_branch[int(row.sucursal_id)].append(row)
    resolver = CampaignV2DispatchBranchResolver(session=session)
    targets = upload_targets(session=session)
    entries = {}
    for branch_id in sorted(scope.allowed_branch_ids):
        row = {"branch_id": branch_id, "status": "BRANCH_UNRESOLVED"}
        if len(by_branch[branch_id]) == 1:
            branch = resolver.resolve(by_branch[branch_id][0].sucursal_canon)
            if branch and branch.sucursal_id == branch_id:
                row["branch"] = branch.sucursal_canon
                try:
                    binding = resolve_dispatch_channel_binding(sucursal_id=branch_id, session=session)
                    if binding is None:
                        row["status"] = "CHANNEL_UNAVAILABLE"
                    else:
                        outbound, _ = resolve_configured_outbound_binding(
                            branch=branch, source_binding=binding, session=session,
                        )
                        if outbound is None:
                            row["status"] = "CHANNEL_UNAVAILABLE"
                        else:
                            channel = str(outbound.provider_channel_id)
                            row["outbound_channel_id"] = channel
                            row["status"] = _template_status(template, channel, stage)
                except (MarketingCampaignV2DispatchConfigError, CampaignV2SenderRoutingConflict):
                    row["status"] = "CHANNEL_INVALID"
        entries[branch_id] = row
    # Upload only to configured, uniquely mapped sender accounts inside scope.
    # Shared effective channels need one upload, not one duplicate per branch.
    by_channel = defaultdict(list)
    for target in targets:
        if target["sucursal_id"] in scope.allowed_branch_ids:
            by_channel[str(target["provider_channel_id"])].append(target["sucursal_id"])
    required = {r["outbound_channel_id"] for r in entries.values() if "outbound_channel_id" in r}
    upload_ids = sorted(min(by_channel[c]) for c in required if by_channel.get(c))
    payload = {**template_payload(stage), "branch_ids": upload_ids}
    return template, entries, payload, sorted(required - set(by_channel))


def template_plan(*, actor_id: int, stage: int = 1):
    scope = _scope(actor_id)
    template, entries, payload, unmapped = _inspect_templates(scope, stage)
    return {
        "status": "TEMPLATE_PRECHECK", "template_id": int(template.id) if template else None,
        "expected_fingerprint": expected_fingerprint(stage), "payload": payload, "stage": stage,
        "branches": list(entries.values()), "unmapped_upload_channels": unmapped,
        "counts": dict(Counter(v["status"] for v in entries.values())),
        "provider_requests": 0, "send_authorized": False,
    }


def _csv_payload(items):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["sucursal", "telefono", "nombre", "pin", "id_socio", "tarifa_actual", "fecha_vencimiento"])
    for row, branch in sorted(items, key=lambda x: str(x[0].id_socio)):
        writer.writerow([branch, normalize_phone(row.telefono_digits), row.nombre, row.pin,
                         str(row.id_socio).strip(), row.tarifa, row.fecha_vencimiento_date.isoformat()])
    return output.getvalue().encode("utf-8")


def _current_exclusion(member, row, closed_row, by_phone, blacklist, resolver, day):
    if row is None:
        return "CURRENT_MEMBER_MISSING_OR_AMBIGUOUS"
    if not row.aplica_kpi or row.fecha_vencimiento_date < day:
        return "CURRENT_MEMBERSHIP_NOT_ELIGIBLE"
    if (not row.fecha_ingreso_local or (day - row.fecha_ingreso_local.date()).days < 30
            or row.fecha_ingreso_local != closed_row.fecha_ingreso_local
            or not row.pin or str(row.pin).strip() != str(closed_row.pin).strip()):
        return "CURRENT_IDENTITY_CHANGED"
    branch = resolver.resolve(row.sucursal_raw)
    if branch is None or branch.sucursal_id != member.branch_id:
        return "CURRENT_BRANCH_CHANGED_OR_UNRESOLVED"
    phone = normalize_phone(row.telefono_digits)
    if not phone or not str(row.nombre or "").strip():
        return "INVALID_CURRENT_CONTACT"
    if phone != normalize_phone(closed_row.telefono_digits):
        return "CURRENT_PHONE_CHANGED"
    if len(by_phone[phone]) != 1:
        return "SHARED_CURRENT_PHONE"
    if phone in blacklist:
        return "BLACKLISTED"
    return None


def campaign_plan(*, cutoff: date, actor_id: int, live: bool = False, now: datetime | None = None,
                  operational: bool = False, _contact_filter=None, _collect=None):
    """Simulate importer only; do not grant consent or authorize dispatch.

    Historical mode reads the persisted source. Live preview additionally
    intersects with the latest closed attendance window and today's fresh
    canonical active snapshot. Same-day attendance is not certified here.
    """
    if (_contact_filter is not None or _collect is not None) and not (live and operational):
        raise retention.RetentionPreviewBlocked("INTERNAL_DISPATCH_PLAN_REQUIRES_LIVE")
    at = now or datetime.now(timezone.utc)
    retention._closed_cutoff(cutoff, at)
    scope = _scope(actor_id)
    session = db.session
    run = session.query(Run).filter_by(cutoff_date=cutoff).first()
    if run is None or run.evidence.get("rule_version") != retention.RULE_VERSION:
        raise retention.RetentionPreviewBlocked("FROZEN_COHORT_MISSING_OR_VERSION_MISMATCH")
    if set(run.evidence["branch_ids"]) != set(scope.allowed_branch_ids):
        raise retention.RetentionPreviewBlocked("FROZEN_SCOPE_MISMATCH")
    members = session.query(Member).filter_by(run_id=run.id).all()
    if len(members) != run.evidence["candidate_count"]:
        raise retention.RetentionPreviewBlocked("FROZEN_COHORT_COUNT_MISMATCH")
    snap, rows = retention._exact_snapshot(cutoff)
    if snap.id != run.evidence["active_snapshot_id"]:
        raise retention.RetentionPreviewBlocked("FROZEN_ACTIVE_SOURCE_CHANGED")
    original, phones = retention._row_index(rows)
    resolver = CampaignV2DispatchBranchResolver(session=session)
    history = load_history(session=session)
    by_member_history, by_phone_history = defaultdict(list), defaultdict(list)
    for event in history:
        if event.member_id:
            by_member_history[event.member_id].append(event)
        if event.phone:
            by_phone_history[event.phone].append(event)
    fresh_evidence = None
    if live:
        day = at.astimezone(retention.TIJUANA).date()
        closed = day - timedelta(days=1)
        if (closed - cutoff).days > 1:
            raise retention.RetentionPreviewBlocked("LIVE_PREVIEW_WINDOW_EXPIRED")
        evidence, latest = retention._evaluate(closed, scope)
        latest_eligible = {x["member_id"]: x for x in latest if x["exclusion"] is None}
        latest_snap, latest_rows = retention._exact_snapshot(closed)
        if latest_snap.id != evidence["active_snapshot_id"]:
            raise retention.RetentionPreviewBlocked("LATEST_CLOSED_SOURCE_CHANGED")
        closed_index, _ = retention._row_index(latest_rows)
        current, current_rows = retention._exact_snapshot(day)
        captured = current.captured_at
        if (captured.tzinfo is None or captured.utcoffset() is None
                or captured.astimezone(retention.TIJUANA).date() != day
                or not timedelta(0) <= at - captured <= timedelta(minutes=MAX_AGE_MINUTES)):
            raise retention.RetentionPreviewBlocked("CURRENT_ACTIVE_SNAPSHOT_STALE")
        current_index, current_phones = retention._row_index(current_rows)
        # Current roster coverage cannot be inferred from the historical cohort.
        covered = {b.sucursal_id for r in current_rows
                   if (b := resolver.resolve(r.sucursal_raw))}
        if set(scope.allowed_branch_ids) - covered:
            raise retention.RetentionPreviewBlocked("CURRENT_ACTIVE_BRANCH_COVERAGE_MISSING")
        fresh_evidence = {"closed_attendance_date": closed.isoformat(),
                          "closed_active_snapshot_id": int(latest_snap.id),
                          "closed_attendance_run_ids": evidence["attendance_run_ids"],
                          "current_active_snapshot_id": int(current.id),
                          "current_active_captured_at": captured.isoformat(),
                          "current_active_rejected_rows": int(current.row_count_rejected),
                          "same_day_attendance_verified": False}
    blacklist = get_blacklisted_phones(
        phones=[r.telefono_digits for r in (current_rows if live else rows)], session=session,
    )
    grouped = defaultdict(list)
    excluded = Counter()
    for member in members:
        if member.exclusion is not None:
            excluded["FROZEN_" + member.exclusion] += 1
            continue
        matches = original.get(member.member_id, ())
        if len(matches) != 1:
            excluded["FROZEN_MEMBER_MISSING_OR_AMBIGUOUS"] += 1
            continue
        row = matches[0]
        branch = resolver.resolve(row.sucursal_raw)
        phone = normalize_phone(row.telefono_digits)
        if (branch is None or branch.sucursal_id != member.branch_id or not row.aplica_kpi
                or row.fecha_vencimiento_date < cutoff or not phone or not row.pin
                or not str(row.nombre or "").strip() or len(phones[phone]) != 1):
            excluded["FROZEN_CONTACT_UNVERIFIED"] += 1
            continue
        if live:
            eligible = latest_eligible.get(member.member_id)
            if not eligible or eligible["branch_id"] != member.branch_id:
                excluded["LATEST_CLOSED_NOT_CANDIDATE"] += 1
                continue
            closed_matches = closed_index.get(member.member_id, ())
            current_matches = current_index.get(member.member_id, ())
            if len(closed_matches) != 1:
                excluded["LATEST_CLOSED_MEMBER_AMBIGUOUS"] += 1
                continue
            if (normalize_phone(closed_matches[0].telefono_digits) != phone
                    or str(closed_matches[0].pin).strip() != str(row.pin).strip()
                    or closed_matches[0].fecha_ingreso_local != row.fecha_ingreso_local):
                excluded["IDENTITY_CHANGED_SINCE_DETECTION"] += 1
                continue
            current_row = current_matches[0] if len(current_matches) == 1 else None
            reason = _current_exclusion(member, current_row, closed_matches[0], current_phones, blacklist, resolver, day)
            if reason:
                excluded[reason] += 1
                continue
            row = current_row
        elif phone in blacklist:
            excluded["BLACKLISTED"] += 1
            continue
        relevant = set(by_member_history[member.member_id]) | set(by_phone_history[normalize_phone(row.telefono_digits)])
        decision = next_contact(member_id=member.member_id, phone=normalize_phone(row.telefono_digits),
                                history=relevant, now=at)
        if decision.stage is None:
            excluded[decision.reason] += 1
            continue
        if _contact_filter is not None:
            reason = _contact_filter(row, member.branch_id)
            if reason:
                excluded[reason] += 1
                continue
        grouped[(member.branch_id, decision.stage)].append((row, branch.sucursal_canon))
    reports = []
    dispatch_plans = []
    inspections = {stage: _inspect_templates(scope, stage)
                   for stage in sorted({stage for _, stage in grouped})}
    for (branch_id, stage), items in sorted(grouped.items()):
        template, entries, _, _ = inspections[stage]
        route = entries[branch_id]
        report = {**route, "potential_recipients": len(items),
                  "stage": stage, "template_name": TEMPLATE_NAMES[stage],
                  "template_id": int(template.id) if template else None,
                  "campaign_name": f"{CAMPAIGN_PREFIX}{cutoff.isoformat()} - {route.get('branch', branch_id)} - {stage}"}
        if route["status"] == "CATALOG_APPROVED_PRECHECK_ONLY":
            canon = route["branch"]
            try:
                args = dict(
                    file_bytes=_csv_payload(items), filename=f"retention_{cutoff.isoformat()}.csv",
                    name=report["campaign_name"], purpose=PURPOSE, template_id=template.id,
                    allowed_sucursal_keys=[canon], session=session,
                )
                dispatch = None
                if operational:
                    plan, dispatch = rehearse_excel_dispatch(**args, now=at)
                else:
                    plan = preview_excel_campaign(**args)
                if (plan["unique_recipient_count"] != len(items)
                        or plan["blacklist_excluded_count"] != 0
                        or plan["branch_counts"] != {canon: len(items)}):
                    report["status"] = "IMPORT_AUDIENCE_CHANGED"
                else:
                    report["status"] = "IMPORT_PREVIEW_MATCH"
                    report["preview_fingerprint"] = plan["preview_fingerprint"]
                    if operational:
                        expected_phones = {normalize_phone(r.telefono_digits) for r, _ in items}
                        if (not dispatch.ready or len(dispatch.batches) != 1
                                or dispatch.mode != "IMMEDIATE"
                                or set(dispatch.sendable_phones) != expected_phones
                                or len(dispatch.sendable_phones) != len(items)
                                or dispatch.batches[0].sucursal_canon != canon
                                or str(dispatch.batches[0].provider_channel_id) != route["outbound_channel_id"]):
                            report["operational_status"] = "DISPATCH_PREFLIGHT_BLOCKED"
                        else:
                            from app.services.marketing_retention_operational_preview import quote_rehearsal
                            quote = quote_rehearsal(dispatch)
                            report["operational_status"] = "DISPATCH_PREFLIGHT_MATCH" if quote else "QUOTE_BLOCKED"
                            if quote:
                                report["maximum_estimated_usd"] = quote
                                dispatch_plans.append((report, dispatch))
                                if _collect is not None:
                                    _collect(report, args, tuple(items))
            except (ExcelCampaignImportValidationError, MarketingCampaignV2DispatchConfigError, CampaignV2SenderRoutingConflict):
                report["status"] = "IMPORT_PREVIEW_BLOCKED"
        reports.append(report)
    if live:
        current_after, _ = retention._exact_snapshot(day)
        closed_after, _ = retention._exact_snapshot(closed)
        coverage = retention._coverage(closed - timedelta(days=retention.health.RETENTION_WINDOW_DAYS - 1),
                                       closed, scope.allowed_branch_ids)
        if (current_after.id != current.id or closed_after.id != latest_snap.id
                or coverage["attendance_run_ids"] != evidence["attendance_run_ids"]):
            raise retention.RetentionPreviewBlocked("LIVE_SOURCE_CHANGED_RETRY")
    result = {
        "status": "CAMPAIGN_PLAN_READ_ONLY", "run_id": int(run.id), "cutoff_date": cutoff.isoformat(),
        "mode": "LIVE_CLOSED_ATTENDANCE_PREVIEW" if live else "HISTORICAL_PREVIEW",
        "template_names": TEMPLATE_NAMES,
        "template_id": reports[0]["template_id"] if len(inspections) == 1 else None,
        "template_name": reports[0]["template_name"] if len(inspections) == 1 else None,
        "history_as_of": at.isoformat(),
        "history_events": len(history), "rotation_policy": "CYCLE_1_2_3_4",
        "cooldown_preview_checked": True,
        "candidate_count": len(members), "potential_recipients": sum(len(v) for v in grouped.values()),
        "excluded": dict(excluded), "branches": reports,
        "import_matched_recipients": sum(r["potential_recipients"] for r in reports if r["status"] == "IMPORT_PREVIEW_MATCH"),
        "current_sources": fresh_evidence, "consent_verified": False, "cooldown_verified": False,
        "campaigns_created": 0, "provider_requests": 0, "send_authorized": False,
    }
    if operational:
        from app.services.marketing_retention_operational_preview import operational_summary
        result["operational"] = operational_summary(
            reports=reports, plans=dispatch_plans, session=session, now=at,
        )
    return result
