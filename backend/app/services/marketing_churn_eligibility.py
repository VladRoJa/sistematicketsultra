"""Read-only monthly churn eligibility rules; never prepares or sends campaigns."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Iterable

from app.services.marketing_phone import normalize_phone
from app.services.marketing_tariff_normalization import normalize_marketing_tariff_key

ELIGIBLE = "ELIGIBLE"
EXCLUDED = "EXCLUDED"
UNCLASSIFIED = "UNCLASSIFIED"
CONFLICT = "CONFLICT"


def classify_tariffs(rows: Iterable[tuple[Any, Any]]) -> dict[str, str]:
    """Use only the approved prior-month KPI flag, never infer from tariff names."""
    by_tariff: dict[str, set[str]] = defaultdict(set)
    for tariff, kpi in rows:
        key = normalize_marketing_tariff_key(tariff)
        if key:
            by_tariff[key].add(
                ELIGIBLE if kpi is True else EXCLUDED if kpi is False else CONFLICT
            )
    return {
        key: next(iter(values)) if len(values) == 1 else CONFLICT
        for key, values in by_tariff.items()
    }


def debt_segment(value: Any) -> str | None:
    """A = exactly zero, B = positive; invalid or negative balances never qualify."""
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0:
        return None
    return "A" if amount == 0 else "B"


def normalize_member_id(value: Any) -> str | None:
    """Only the source IdSocio qualifies; do not derive it from a PIN."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.fullmatch(r"[0-9]{1,64}", value) or int(value) == 0:
        return None
    return value


@dataclass(frozen=True, slots=True)
class ChurnCandidate:
    episode_id: int
    member_id: str
    branch_key: str
    segment: str


def evaluate_potential(
    rows: Iterable[Any],
    *,
    tariff_status: dict[str, str],
    current_status: dict[int, str],
    covered_branches: set[str],
    active_member_ids: set[str],
    blacklisted_phones: set[str],
) -> tuple[dict[str, Any], tuple[ChurnCandidate, ...]]:
    """Aggregate potential recipients and internal identity-only candidates.

    All input episodes must already be selected for the current month.
    Unknown status/coverage and cross-identity phone collisions fail closed.
    Only the internal return contains IDs; never expose it in a public preview.
    """
    rows = tuple(rows)
    owners: dict[str, set[tuple[str, str]]] = defaultdict(set)
    episodes_by_member: dict[str, set[int]] = defaultdict(set)
    for row in rows:
        phone = normalize_phone(row.telefono_digits)
        member_id = normalize_member_id(row.id_socio)
        if member_id:
            episodes_by_member[member_id].add(row.id)
        if phone:
            # A missing ID cannot establish that two records are the same person.
            identity = ("id", member_id) if member_id else ("episode", str(row.id))
            owners[phone].add(identity)

    branches: dict[str, Counter] = defaultdict(Counter)
    counts: Counter = Counter()
    candidates: list[ChurnCandidate] = []
    for row in rows:
        branch = row.sucursal_key
        phone = normalize_phone(row.telefono_digits)
        member_id = normalize_member_id(row.id_socio)
        status = tariff_status.get(normalize_marketing_tariff_key(row.tarifa), UNCLASSIFIED)
        segment = debt_segment(row.adeudo)
        if status != ELIGIBLE:
            reason = "KPI_" + status
        elif branch not in covered_branches:
            reason = "BRANCH_COVERAGE_UNVERIFIED"
        elif (member_id is not None and member_id in active_member_ids) or current_status.get(row.id) == "ACTIVE_CONFIRMED":
            reason = "ACTIVE_CONFIRMED"
        elif current_status.get(row.id) != "NOT_FOUND":
            reason = "CURRENT_STATUS_UNVERIFIED"
        elif segment is None:
            reason = "INVALID_DEBT"
        elif member_id is None:
            reason = "MISSING_MEMBER_ID"
        elif not row.pin or not phone:
            reason = "INVALID_IDENTITY_OR_PHONE"
        elif len(owners[phone]) != 1:
            reason = "SHARED_PHONE"
        elif len(episodes_by_member[member_id]) != 1:
            reason = "AMBIGUOUS_MEMBER_EPISODES"
        elif phone in blacklisted_phones:
            reason = "BLACKLISTED_PHONE"
        elif not str(row.nombre or "").strip():
            reason = "MISSING_NAME"
        else:
            reason = "POTENTIAL_" + segment
            candidates.append(ChurnCandidate(row.id, member_id, branch, segment))
        counts[reason] += 1
        branches[branch][reason] += 1

    potential = counts["POTENTIAL_A"] + counts["POTENTIAL_B"]
    return {
        "total_episodes": len(rows),
        "potential": potential,
        "send_authorized": False,
        "dispatchable_count": 0,
        "pending_gates": [
            "SOURCE_FRESHNESS_AND_BRANCH_COMPLETENESS", "FINAL_SUPPRESSION_AND_PREFLIGHT",
            "APPROVED_TEMPLATE_AND_CHANNEL", "DEPENDENCY_AND_SEND_AUTHORIZATION",
        ],
        "counts": dict(sorted(counts.items())),
        "branches": {
            branch: dict(sorted(values.items()))
            for branch, values in sorted(branches.items())
        },
    }, tuple(candidates)


def build_potential_preview(rows: Iterable[Any], **kwargs: Any) -> dict[str, Any]:
    """Public aggregate-only preview; never expose recipient identity."""
    result, _ = evaluate_potential(rows, **kwargs)
    return result
