"""Validated source of commercial authorizations; never infer opt-in from a phone."""
from datetime import date
from hashlib import sha256
import json
import os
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

FILE_POLICY = "INDIVIDUAL_FILE"
CONTRACT_POLICY = "GASCA_PASS_CONTRACT_ATTESTED"

def authorization_policy(day):
    """Explicit corporate declaration, not proof of individual consent.

    Never silently fall back from a configured file to corporate policy.
    The organization must ensure every eligible pass is covered and
    revocations are synchronized to the Suite opt-out list.
    """
    mode = os.getenv("PASS_CONVERSION_CONTACT_POLICY", FILE_POLICY).strip()
    path = os.getenv("PASS_CONVERSION_AUTHORIZATION_FILE", "").strip()
    if mode == FILE_POLICY:
        phones, digest = read_authorizations(path, day)
        return phones, digest, FILE_POLICY
    if mode != CONTRACT_POLICY or path:
        raise ValueError("PASS_CONVERSION_CONTACT_POLICY_INVALID")
    reference = os.getenv("PASS_CONVERSION_CONTRACT_REFERENCE", "").strip()
    if (os.getenv("PASS_CONVERSION_CONTRACT_ATTESTED", "false").strip().lower() != "true"
            or not reference or len(reference) > 160 or not reference.isprintable()):
        raise ValueError("PASS_CONVERSION_CONTRACT_NOT_ATTESTED")
    material = dict(policy=CONTRACT_POLICY, reference=reference, day=day.isoformat(),
                    history_start=os.getenv("PASS_CONVERSION_HISTORY_START", ""),
                    operator=os.getenv("PASS_CONVERSION_OPERATOR_ID", ""))
    digest = sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    # None means declared corporate coverage of verified pass records only.
    return None, digest, CONTRACT_POLICY
