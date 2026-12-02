"""Read-only dispatch rehearsal and budget assessment. Never authorizes SEND."""
from decimal import Decimal, InvalidOperation
import os
from types import SimpleNamespace

from app.services.marketing_campaign_v2_usd_pricing_service import (
    USD_RATE_VERSION, USD_PER_DELIVERED, estimate_automatic_usd_maximum,
    calculate_delivered_cost_usd,
)
from app.services.marketing_campaign_v2_quota_service import assess_preflight_capacity


def quote_rehearsal(plan):
    quote = estimate_automatic_usd_maximum(plan=plan)
    return quote["maximum_estimated_usd"] if quote["status"] == "COMPLETE" else None


def _budget():
    raw = os.getenv("RETENTION_IVENTAS_MAX_RUN_USD", "").strip()
    if not raw:
        return None, "BUDGET_NOT_CONFIGURED"
    try:
        value = Decimal(raw)
        if not value.is_finite() or value <= 0 or value > Decimal("1000000"):
            raise ValueError()
        if value != value.quantize(Decimal("0.0001")):
            raise ValueError()
    except (InvalidOperation, ValueError):
        return None, "BUDGET_INVALID"
    return value, None


def operational_summary(*, reports, plans, session, now):
    """Assess combined demand using the *same* quota policy as new approvals.

    Never reserve a quota, persist PII or expose synthetic dispatch fingerprints.
    No recipient is authorized, even if all technical checks pass.
    """
    batches = [b for _, plan in plans for b in plan.batches]
    phones = [p for _, plan in plans for p in plan.sendable_phones]
    if len(phones) != len(set(phones)):
        # Must never silently shrink or repeat a contact across cohorts.
        for report, _ in plans:
            report["operational_status"] = "CROSS_COHORT_PHONE_CONFLICT"
        batches = []
        plans = []
        phones = []
    cap = assess_preflight_capacity(
        plan=SimpleNamespace(batches=tuple(batches)), session=session, now=now,
    ) if batches else None
    reviewed = 0
    if cap:
        rows = cap["batches"]
        if len(rows) != len(plans):
            raise RuntimeError("RETENTION_CAPACITY_PROJECTION_MISMATCH")
        for (report, plan), row in zip(plans, rows):
            batch = plan.batches[0]
            if (row["sucursal_canon"] != batch.sucursal_canon
                    or row["provider_channel_id"] != batch.provider_channel_id
                    or row["recipients"] != len(batch.recipients)):
                raise RuntimeError("RETENTION_CAPACITY_PROJECTION_MISMATCH")
            report["capacity"] = {
                "recommendation": row["recommendation"],
                "blocking_reason": row["blocking_reason"],
                "restriction_kind": row.get("restriction_kind"),
                "operator_channel_cap": row.get("operator_channel_cap"),
                "suite_channel_attempted": row.get("suite_channel_attempted"),
                "suite_channel_reserved": row.get("suite_channel_reserved"),
            }
            if row["recommendation"] == "CAPACITY_REVIEWED":
                reviewed += row["recipients"]
                report["operational_status"] = "TECHNICAL_PREVIEW_MATCH"
            else:
                report["operational_status"] = "CAPACITY_REVIEW_HOLD"
    estimate = calculate_delivered_cost_usd(billed_deliveries=len(phones))
    reviewed_estimate = calculate_delivered_cost_usd(billed_deliveries=reviewed)
    potential = sum(r["potential_recipients"] for r in reports)
    potential_estimate = calculate_delivered_cost_usd(billed_deliveries=potential)
    limit, error = _budget()
    # Budget must cover all eligible potential contacts, even blocked groups.
    budget_status = error or (
        "BUDGET_WITHIN_LIMIT" if Decimal(potential_estimate) <= limit else "BUDGET_EXCEEDED"
    )
    blockers = ["CONSENT_SOURCE_NOT_VERIFIED", "SAME_DAY_ATTENDANCE_NOT_VERIFIED",
                "WORKER_MANDATE_NOT_IMPLEMENTED", "FINAL_CONTACT_GATE_NOT_AUTHORIZED"]
    if budget_status != "BUDGET_WITHIN_LIMIT":
        blockers.append(budget_status)
    return {
        "status": "OPERATIONAL_PREVIEW_ONLY",
        "groups": len(reports), "preflight_matched_recipients": len(phones),
        "capacity_reviewed_recipients": reviewed,
        "capacity_held_recipients": len(phones) - reviewed,
        "capacity_basis": cap["basis"] if cap else None,
        "actual_meta_remaining": None, "rate_version": USD_RATE_VERSION,
        "unit_cost_usd": str(USD_PER_DELIVERED),
        "maximum_potential_estimated_usd": potential_estimate,
        "maximum_preflight_estimated_usd": estimate,
        "maximum_capacity_reviewed_estimated_usd": reviewed_estimate,
        "budget_limit_usd": format(limit, ".4f") if limit is not None else None,
        "budget_status": budget_status, "blockers": blockers,
        "campaigns_created": 0, "reservations_created": 0, "jobs_enqueued": 0,
        "provider_requests": 0, "send_authorized": False,
    }
