"""Append-only observations of current iVentas template classifications."""
import hashlib
import json
from datetime import datetime
from sqlalchemy import text


def _timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Inventory timestamps must include timezone")
    return parsed


def parse_inventory(raw):
    branches, pairs, observed = set(), {}, []
    for line in raw.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        branch = row["sucursal_id"]
        if type(branch) is not int or branch <= 0 or branch in branches or row["status"] != "OK":
            raise ValueError("Incomplete or duplicate inventory branch")
        branches.add(branch)
        at = _timestamp(row["observed_at"])
        observed.append(at)
        if not isinstance(row["templates"], list) or not row["templates"]:
            raise ValueError("Empty inventory branch")
        for item in row["templates"]:
            name, channel, identity = (item[k] for k in ("name", "channelId", "id"))
            if not all(isinstance(x, str) and x.strip() for x in (name, channel, identity)):
                raise ValueError("Missing template identity")
            created = _timestamp(item["createdAt"])
            if created > at:
                raise ValueError("Template created after observation")
            key = (name.strip().casefold(), channel)
            record = {"id": identity, "category": item["category"],
                      "status": item["status"], "created_at": created, "observed_at": at}
            if key in pairs:
                raise ValueError("Duplicate template/channel pair")
            pairs[key] = record
    if not branches:
        raise ValueError("Empty inventory")
    return {"observed_at": max(observed), "branch_count": len(branches), "pairs": pairs}


def store_inventory(session, raw):
    inventory = parse_inventory(raw)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    result = session.execute(text("""
        INSERT INTO marketing_iventas_inventory_snapshots (observed_at, raw_jsonl, sha256)
        VALUES (:at, :raw, :sha)
        ON CONFLICT (sha256) DO NOTHING RETURNING id
    """), {"at": inventory["observed_at"], "raw": raw, "sha": digest})
    return result.scalar_one_or_none() is not None


def read_latest_inventory(session):
    raw = session.execute(text("""
        SELECT raw_jsonl FROM marketing_iventas_inventory_snapshots
        ORDER BY observed_at DESC, id DESC LIMIT 1
    """)).scalar_one_or_none()
    return parse_inventory(raw) if raw is not None else None


def observed_category(row, inventory):
    if not inventory:
        return None
    key = (str(row["template_name"]).strip().casefold(), row["provider_channel_id"])
    entry = inventory["pairs"].get(key)
    if (entry is None or entry["status"] != "accepted"
            or entry["category"] not in {"MARKETING", "UTILITY"}
            or entry["created_at"] > row["submitted_at"]):
        return None
    return entry["category"]
