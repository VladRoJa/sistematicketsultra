"""Banxico FIX (determination date), reference conversion only."""
import hashlib
import json
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

import requests
from sqlalchemy import text

SERIES = "SF43718"
URL = "https://www.banxico.org.mx/SieAPIRest/service/v1/series/SF43718/datos"
CDMX = ZoneInfo("America/Mexico_City")
FIRST_MONTH = date(2026, 9, 1)
LOOKBACK = timedelta(days=7)


def _validate_month(start, end):
    if start < FIRST_MONTH or start.day != 1 or not start <= end <= start.replace(day=monthrange(start.year, start.month)[1]):
        raise ValueError("Invalid FIX capture period")


def parse_fix(raw, start, end):
    _validate_month(start, end)
    series = json.loads(raw)["bmx"]["series"]
    if len(series) != 1 or series[0]["idSerie"] != SERIES:
        raise ValueError("Unexpected FIX series")
    rates, seen = {}, set()
    for row in series[0]["datos"]:
        day = datetime.strptime(row["fecha"], "%d/%m/%Y").date()
        if day in seen or not start - LOOKBACK <= day <= end:
            raise ValueError("Invalid FIX date")
        seen.add(day)
        value = row["dato"]
        if value == "N/E":
            continue
        amount = Decimal(value)
        if not amount.is_finite() or amount <= 0 or amount >= 1000:
            raise ValueError("Invalid FIX value")
        rates[day] = amount
    days = sorted(rates)
    if not days or days[0] > start or end-days[-1] > LOOKBACK:
        raise ValueError("Insufficient FIX coverage")
    if any(b-a > LOOKBACK for a,b in zip(days,days[1:])):
        raise ValueError("Unexpected FIX gap")
    return rates


def fetch_fix(token, start, end, *, timeout=25):
    _validate_month(start, end)
    if not token:
        raise ValueError("Missing Banxico token")
    response = requests.get(f"{URL}/{start-LOOKBACK}/{end}",
                            headers={"Bmx-Token": token, "Accept": "application/json"},
                            timeout=timeout, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("Banxico FIX request unsuccessful")
    raw = response.text
    parse_fix(raw, start, end)
    return raw


def store_fix(session, raw, start, end, *, observed_at=None):
    parse_fix(raw, start, end)
    at = observed_at or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("FIX observation must have timezone")
    local = at.astimezone(CDMX)
    if end > local.date() or (end == local.date() and local.hour < 13):
        raise ValueError("FIX capture before publication window")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    result = session.execute(text("""
        INSERT INTO marketing_iventas_fix_snapshots (month_start, through_date, observed_at, raw_json, sha256)
        VALUES (:start,:end,:at,:raw,:sha)
        ON CONFLICT (month_start, through_date, sha256) DO NOTHING RETURNING id
    """), {"start":start,"end":end,"at":at,"raw":raw,"sha":digest})
    return result.scalar_one_or_none() is not None


def has_fix_capture(session, start, end):
    return bool(session.execute(text("""
        SELECT EXISTS(SELECT 1 FROM marketing_iventas_fix_snapshots
        WHERE month_start=:start AND through_date>=:end)
    """), {"start":start,"end":end}).scalar_one())


def read_period_fix(session, start, end):
    if start < FIRST_MONTH or not start <= end <= start + timedelta(days=30):
        raise ValueError("Invalid reference period")
    rates, observed = {}, []
    month = start.replace(day=1)
    while month <= end:
        limit = min(end,month.replace(day=monthrange(month.year,month.month)[1]))
        row = session.execute(text("""
            SELECT through_date, observed_at, raw_json FROM marketing_iventas_fix_snapshots
            WHERE month_start=:month AND through_date>=:limit
            ORDER BY through_date ASC, observed_at DESC, id DESC LIMIT 1
        """), {"month":month,"limit":limit}).mappings().first()
        if row is None:
            return None
        parsed = parse_fix(row["raw_json"],month,row["through_date"])
        observed.append(row["observed_at"])
        for day,value in parsed.items():
            if day <= end and (day >= month or month == start.replace(day=1)):
                rates[day] = value
        month = limit + timedelta(days=1)
    dates = sorted(day for day in rates if start <= day <= end)
    if dates:
        value = sum((rates[day] for day in dates),Decimal(0))/len(dates)
        method = "FIX_PERIOD_MEAN"
    else:
        previous = sorted(day for day in rates if day < start)
        if not previous or end-previous[-1] > LOOKBACK:
            return None
        dates = [previous[-1]]
        value = rates[dates[0]]
        method = "FIX_LAST_AVAILABLE"
    return {"source":"Banxico","series":SERIES,"method":method,
            "rate":format(value.quantize(Decimal("0.00000001"),rounding=ROUND_HALF_UP),"f"),
            "quote_count":len(dates),"first_quote":dates[0].isoformat(),
            "last_quote":dates[-1].isoformat(),"from":start.isoformat(),"to":end.isoformat(),
            "observed_at":max(observed).isoformat()}


def attach_dashboard_fix(session, result, start, end):
    cache = {}
    def resolve(a,b):
        key=(a,b)
        if key not in cache:
            cache[key]=read_period_fix(session,a,b)
        return cache[key]
    result["fx"] = resolve(start,end)
    history = result.get("history")
    if history:
        for period in [*history["monthly"],history["selected"],history["previous"]]:
            if period:
                period["fx"] = resolve(date.fromisoformat(period["from"]),date.fromisoformat(period["to"]))
    return result
