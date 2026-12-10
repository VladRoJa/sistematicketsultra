"""Validated source of commercial authorizations; never infer opt-in from a phone."""
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from app.services.marketing_phone import normalize_phone

VERSION = "PASS_CONVERSION_AUTHORIZATION_V1"

def read_authorizations(path, day):
    if not path:
        raise ValueError("PASS_CONVERSION_AUTHORIZATION_SOURCE_MISSING")
    try:
        with Path(path).open("rb") as source:
            raw = source.read(5 * 1024 * 1024 + 1)
        if not raw or len(raw) > 5 * 1024 * 1024:
            raise ValueError()
        doc = json.loads(raw)
        if (not isinstance(doc, dict) or doc.get("version") != VERSION
                or not isinstance(doc.get("source_ref"), str) or not doc["source_ref"].strip()
                or not isinstance(doc.get("authorizations"), list)
                or date.fromisoformat(doc["as_of"]) > day
                or date.fromisoformat(doc["valid_through"]) < day
                or date.fromisoformat(doc["valid_through"]) < date.fromisoformat(doc["as_of"])):
            raise ValueError()
        seen = set()
        phones = set()
        for item in doc["authorizations"]:
            phone = item["phone"]
            if (not isinstance(phone, str) or normalize_phone(phone) != phone or phone in seen
                    or not isinstance(item.get("evidence_ref"), str) or not item["evidence_ref"].strip()
                    or item.get("status") not in {"AUTHORIZED", "REVOKED"}):
                raise ValueError()
            seen.add(phone)
            if (item["status"] == "AUTHORIZED"
                    and date.fromisoformat(item["authorized_on"]) <= day <= date.fromisoformat(item["expires_on"])):
                phones.add(phone)
        return phones, sha256(raw).hexdigest()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("PASS_CONVERSION_AUTHORIZATION_SOURCE_INVALID") from None
