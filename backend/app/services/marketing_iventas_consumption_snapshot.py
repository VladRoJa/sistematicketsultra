"""Raw-first persistence and read-through normalization for observed costs."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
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
