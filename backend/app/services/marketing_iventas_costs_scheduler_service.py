"""Bounded, opt-in costs collection for the existing marketing worker.

Only exact provider periods are persisted; overlapping MTD observations are
never added together. One provider request per cycle, no network call in a DB
transaction. Closed months are complete only after a post-close capture.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.extensions import db
from app.integrations.iventas.costs_client import fetch_iventas_costs_raw
from app.services.marketing_iventas_consumption_snapshot import read_latest_observation, store_observation

LOGGER = logging.getLogger(__name__)
CDMX = ZoneInfo("America/Mexico_City")
FIRST_MONTH = date(2026, 9, 1)
INTERVAL = timedelta(minutes=15)
PARTIAL_RETRY = timedelta(hours=6)
_NEXT_CYCLE_AT = None
_RETRY_BY_PERIOD = {}


def costs_capture_enabled():
    return os.getenv("IVENTAS_COSTS_AUTO_CAPTURE_ENABLED", "").strip().lower() in {"true", "1", "yes", "on"}


def next_month(day):
    return date(day.year + (day.month == 12), 1 if day.month == 12 else day.month + 1, 1)


def candidate_periods(today):
    if today < FIRST_MONTH:
        return []
    current = today.replace(day=1)
    result = [(current, today)]
    cursor = FIRST_MONTH
    while cursor < current:
        following = next_month(cursor)
        result.append((cursor, following - timedelta(days=1)))
        cursor = following
    return result


def needs_capture(report, end, now):
    if not report:
        return True
    as_of = datetime.fromisoformat(report["data_as_of"].replace("Z", "+00:00")).astimezone(CDMX)
    if not report["complete"]:
        return now - as_of >= PARTIAL_RETRY
    if end == now.date():
        # One complete observation per CDMX day, not every poll.
        return as_of.date() < now.date()
    return report["period"]["includesToday"] or as_of.date() <= end


def run_iventas_costs_capture_if_due(*, now, session=None, fetch=None):
    global _NEXT_CYCLE_AT
    if not costs_capture_enabled():
        return None
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone aware")
    now = now.astimezone(CDMX)
    if _NEXT_CYCLE_AT is not None and now < _NEXT_CYCLE_AT:
        return None
    _NEXT_CYCLE_AT = now + INTERVAL
    key = (os.getenv("IVENTAS_COSTS_API_KEY") or "").strip()
    if not key:
        LOGGER.warning("iVentas costs capture enabled without read:costs credential.")
        return None
    session = db.session if session is None else session
    fetch = fetch_iventas_costs_raw if fetch is None else fetch
    selected = None
    try:
        for start, end in candidate_periods(now.date()):
            period = (start, end)
            if _RETRY_BY_PERIOD.get(period, now) > now:
                continue
            report = read_latest_observation(session, start, end)
            if needs_capture(report, end, now):
                selected = period
                break
        # End the read transaction before contacting the provider.
        session.rollback()
        if selected is None:
            return None
        start, end = selected
        raw = fetch(key, start, end, timeout=90)
        result = store_observation(session, raw, start, end)
        session.commit()
        if not result["complete"]:
            _RETRY_BY_PERIOD[selected] = now + PARTIAL_RETRY
        else:
            _RETRY_BY_PERIOD.pop(selected, None)
        LOGGER.info("iVentas costs period=%s..%s complete=%s created=%s",
                    start, end, result["complete"], result["created"])
        return result
    except Exception as exc:
        session.rollback()
        if selected is not None:
            _RETRY_BY_PERIOD[selected] = now + PARTIAL_RETRY
        LOGGER.warning("iVentas costs capture failed period=%s error_type=%s",
                       selected, type(exc).__name__)
        return None
    finally:
        session.remove() if hasattr(session, "remove") else session.close()
