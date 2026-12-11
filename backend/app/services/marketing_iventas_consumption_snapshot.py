"""Raw-first persistence and read-through normalization for observed costs."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from calendar import monthrange
from zoneinfo import ZoneInfo
from decimal import Decimal
from sqlalchemy import text

from app.services.marketing_iventas_consumption_service import normalize_provider_consumption


def parse_observation(raw_json: str, start: date, end: date):
    payload = json.loads(raw_json, parse_float=Decimal)
    report = normalize_provider_consumption(payload, start, end)
    return report


def store_observation(session, raw_json: str, start: date, end: date):
    report = parse_observation(raw_json, start, end)
    digest = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
    as_of = datetime.fromisoformat(report["data_as_of"].replace("Z", "+00:00"))
    result = session.execute(text("""
        INSERT INTO marketing_iventas_cost_snapshots
          (period_from, period_to, data_as_of, raw_json, sha256)
        VALUES (:start, :end, :as_of, :raw, :digest)
        ON CONFLICT (sha256) DO NOTHING RETURNING id
    """), {"start": start, "end": end, "as_of": as_of, "raw": raw_json, "digest": digest})
    # The caller controls transaction boundaries. Never run against the read-only production tunnel.
    return {"created": result.scalar_one_or_none() is not None,
            "sha256": digest, "complete": report["complete"]}


def read_latest_observation(session, start: date, end: date):
    raw = session.execute(text("""
        SELECT raw_json FROM marketing_iventas_cost_snapshots
        WHERE period_from = :start AND period_to = :end
        ORDER BY data_as_of DESC, id DESC LIMIT 1
    """), {"start": start, "end": end}).scalar_one_or_none()
    return parse_observation(raw, start, end) if raw is not None else None



def _summary(report, start, end):
    money = report["reported_consumption"]
    as_of = datetime.fromisoformat(report["data_as_of"].replace("Z", "+00:00"))
    closed = (start.day == 1 and start.year == end.year and start.month == end.month
              and end.day == monthrange(end.year, end.month)[1]
              and not report["period"]["includesToday"]
              and as_of.astimezone(ZoneInfo("America/Mexico_City")).date() > end)
    return {"from": start.isoformat(), "to": end.isoformat(),
            "data_as_of": report["data_as_of"], "complete": report["complete"],
            "closed": closed, "includes_today": report["period"]["includesToday"],
            **{k: money[k] for k in ("total_usd", "subtotal_usd", "iva_usd",
                                      "billable_quantity", "free_quantity")}}


def previous_month_period(start, end):
    """Compare whole months or equal MTD days; never substitute a full month."""
    if start.day != 1 or start.year != end.year or start.month != end.month:
        return None
    previous_end = start - timedelta(days=1)
    previous_start = previous_end.replace(day=1)
    if previous_start < date(2026, 9, 1):
        return None
    if end.day != monthrange(end.year, end.month)[1]:
        if end.day > previous_end.day:
            return None
        previous_end = previous_start.replace(day=end.day)
    return previous_start, previous_end


def read_dashboard_history(session, start, end, current, *, today=None):
    today = today or datetime.now(ZoneInfo("America/Mexico_City")).date()
    # At most twelve calendar months; never sum overlapping MTD snapshots.
    month_index = today.year * 12 + today.month - 1 - 11
    floor = max(date(2026, 9, 1), date(month_index // 12, month_index % 12 + 1, 1))
    rows = session.execute(text("""
        SELECT DISTINCT ON (period_from) period_from, period_to, raw_json
        FROM marketing_iventas_cost_snapshots
        WHERE period_from >= :floor AND period_to <= :today
          AND EXTRACT(DAY FROM period_from) = 1
          AND date_trunc('month', period_from::timestamp) = date_trunc('month', period_to::timestamp)
        ORDER BY period_from, period_to DESC, data_as_of DESC, id DESC
    """), {"floor": floor, "today": today}).mappings()
    monthly = [_summary(parse_observation(row["raw_json"], row["period_from"], row["period_to"]),
                        row["period_from"], row["period_to"]) for row in rows]
    previous = None
    period = previous_month_period(start, end)
    if period:
        prior = read_latest_observation(session, *period)
        if prior is not None:
            previous = _summary(prior, *period)
    selected = _summary(current, start, end) if current else None
    comparable = bool(selected and previous and selected["complete"] and previous["complete"]
                      and (selected["closed"] and previous["closed"]
                           or (end.day != monthrange(end.year, end.month)[1]
                               and (end-start).days == (period[1]-period[0]).days)))
    return {"monthly": monthly, "previous": previous,
            "previous_period": {"from": period[0].isoformat(), "to": period[1].isoformat()} if period else None,
            "comparable": comparable, "selected": selected}
