"""Read-only campaign dispatch-cohort report (CDMX for provider comparison)."""
from __future__ import annotations

from datetime import date
from sqlalchemy import text
from app.services.marketing_iventas_inventory_snapshot import observed_category


_SQL = text("""
WITH cohort AS (
    SELECT p.id, p.campaign_v2_id, p.provider_campaign_id, p.sucursal_canon,
           p.provider_channel_id, p.template_name, p.recipient_count, p.submitted_at,
           c.purpose, c.source,
           COALESCE(NULLIF(c.audience_definition_json::jsonb->'source_metadata'->>'automation_job',''),
                    'UNATTRIBUTED') AS automation_job
    FROM marketing_campaign_v2_provider_campaigns p
    JOIN marketing_campaign_v2_campaigns c ON c.id = p.campaign_v2_id
    WHERE upper(p.provider) = 'IVENTAS' AND p.status = 'SUBMITTED'
      AND p.submitted_at >= (CAST(:start AS date)::timestamp AT TIME ZONE 'America/Mexico_City')
      AND p.submitted_at < ((CAST(:end AS date) + 1)::timestamp AT TIME ZONE 'America/Mexico_City')
), snapshots AS (
    SELECT DISTINCT ON (s.provider_campaign_id) s.provider_campaign_id,
           s.fetched_at, s.raw_sent, s.raw_delivered, s.raw_viewed, s.raw_failed
    FROM marketing_campaign_v2_provider_stats_snapshots s
    JOIN (SELECT DISTINCT provider_campaign_id FROM cohort) c
      ON c.provider_campaign_id = s.provider_campaign_id
    WHERE upper(s.provider) = 'IVENTAS'
    ORDER BY s.provider_campaign_id, s.fetched_at DESC, s.id DESC
)
SELECT c.id, c.campaign_v2_id, c.provider_campaign_id, c.sucursal_canon,
       c.provider_channel_id, c.template_name, c.purpose, c.source,
       c.automation_job, c.recipient_count, c.submitted_at, s.fetched_at,
       COALESCE(e.category, 'PENDING') AS requested_category,
       s.raw_sent, s.raw_delivered, s.raw_viewed, s.raw_failed
FROM cohort c LEFT JOIN snapshots s ON s.provider_campaign_id = c.provider_campaign_id
LEFT JOIN LATERAL (
    SELECT CASE WHEN count(DISTINCT upper(u.template::jsonb->>'category')) = 1
           THEN min(upper(u.template::jsonb->>'category')) END AS category
    FROM marketing_iventas_template_uploads u
    CROSS JOIN LATERAL jsonb_array_elements(u.branches::jsonb) b
    WHERE lower(trim(u.template::jsonb->>'name')) = lower(trim(c.template_name))
      AND b->>'provider_channel_id' = c.provider_channel_id
      AND b->>'status' = 'APPROVED' AND u.updated_at <= c.submitted_at
) e ON true
ORDER BY c.id
""")


def summarize_dispatch_rows(rows):
    """Unknown delivery status remains unknown, not a failed or free message."""
    seen = set()
    totals = {"lots": 0, "lots_with_stats": 0, "recipients": 0,
              "sent_pending": 0, "delivered": 0, "viewed": 0, "failed": 0,
              "received": 0, "without_status": 0, "recipients_without_stats": 0,
              "count_conflict_lots": 0,
              "requested_marketing_received": 0, "requested_utility_received": 0,
              "category_pending_received": 0, "observed_marketing_received": 0,
              "observed_utility_received": 0, "observed_category_pending_received": 0,
              "category_disagreement_received": 0}
    for row in rows:
        key = row["provider_campaign_id"]
        if not key or key in seen:
            raise ValueError("Identidad de lote iVentas ausente o duplicada.")
        seen.add(key)
        n = row["recipient_count"]
        if type(n) is not int or n < 0:
            raise ValueError("Destinatarios inv?lidos.")
        totals["lots"] += 1
        totals["recipients"] += n
        if row["fetched_at"] is None:
            totals["recipients_without_stats"] += n
            totals["without_status"] += n
            continue
        counts = [row[k] for k in ("raw_sent", "raw_delivered", "raw_viewed", "raw_failed")]
        if any(type(x) is not int or x < 0 for x in counts) or sum(counts) > n:
            totals["count_conflict_lots"] += 1
            totals["without_status"] += n
            continue
        totals["lots_with_stats"] += 1
        for key, value in zip(("sent_pending", "delivered", "viewed", "failed"), counts):
            totals[key] += value
        received = counts[1] + counts[2]
        totals["received"] += received
        category = row.get("requested_category")
        key = {"MARKETING": "requested_marketing_received",
               "UTILITY": "requested_utility_received"}.get(category, "category_pending_received")
        totals[key] += received
        observed = row.get("observed_category")
        totals[{"MARKETING": "observed_marketing_received",
                "UTILITY": "observed_utility_received"}.get(observed, "observed_category_pending_received")] += received
        if observed and category in {"MARKETING", "UTILITY"} and observed != category:
            totals["category_disagreement_received"] += received
        totals["without_status"] += n - sum(counts)
    totals["complete"] = totals["lots"] == totals["lots_with_stats"] and totals["without_status"] == 0
    return totals


def read_dispatch_cohort(session, start: date, end: date, *, inventory=None):
    if type(start) is not date or type(end) is not date or start > end:
        raise ValueError("Per?odo inv?lido.")
    rows = [dict(r) for r in session.execute(_SQL, {"start": start, "end": end}).mappings()]
    for row in rows:
        row["observed_category"] = observed_category(row, inventory)
    totals = summarize_dispatch_rows(rows)
    dimensions = {}
    for field in ("sucursal_canon", "template_name", "purpose", "source", "automation_job"):
        groups = {}
        for row in rows:
            groups.setdefault(str(row[field]), []).append(row)
        dimensions[field] = [{"key": key, **summarize_dispatch_rows(group)}
                             for key, group in sorted(groups.items())]
    return {"source": "SUITE_IVENTAS_DISPATCH_COHORT", "basis": "SUBMITTED_AT_CDMX",
            "from": start.isoformat(), "to": end.isoformat(),
            "stats_as_of": max((r["fetched_at"] for r in rows if r["fetched_at"] is not None),
                               default=None),
            "inventory": {"observed_at": inventory["observed_at"].isoformat(),
                          "branch_count": inventory["branch_count"],
                          "template_pairs": len(inventory["pairs"])} if inventory else None,
            "totals": totals, "dimensions": dimensions}
