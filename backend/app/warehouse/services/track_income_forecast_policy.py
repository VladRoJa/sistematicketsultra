"""Income-only forecast calculation policy; no database or publication side effects.

Callers must verify source lineage, month completeness and publication before
constructing these inputs. Missing evidence must not be converted into zero.
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Mapping

ZERO = Decimal("0")
CENT = Decimal("0.01")
MAX_PROVIDER_LAG = 2  # Legacy gate and warning threshold.
PROVIDER_FRESHNESS_POLICY = "same-month-observation-v1"
OFFICIAL_POLICY_VERSION = "remaining-median-3m-v1"
DECEMBER_POLICY_VERSION = "december-national-pace-v1"
OFFICIAL_POLICIES = (OFFICIAL_POLICY_VERSION, DECEMBER_POLICY_VERSION)
SOURCES = ("ultra", "wellhub", "totalpass")


def official_policy_for_date(cutoff: date, *, december_enabled: bool = False) -> str:
    return DECEMBER_POLICY_VERSION if december_enabled and cutoff.month == 12 else OFFICIAL_POLICY_VERSION


@dataclass(frozen=True)
class Observation:
    business_date: date
    amount: Decimal


@dataclass(frozen=True)
class History:
    """One verified comparable: approved close and complete same-day MTD."""

    month: date
    comparable_date: date
    amount: Decimal
    close: Decimal


@dataclass(frozen=True)
class Projection:
    amount: Decimal | None
    method: str
    actual: Decimal | None
    business_date: date | None
    remaining: Decimal | None
    reason: str | None = None


def preceding_months(cutoff: date) -> tuple[date, ...]:
    result = []
    year, month = cutoff.year, cutoff.month
    for _ in range(3):
        month -= 1
        if month == 0:
            year, month = year - 1, 12
        result.append(date(year, month, 1))
    return tuple(result)


def _missing(reason: str) -> Projection:
    return Projection(None, "unavailable", None, None, None, reason)


def _valid(
    obs: Observation | None, cutoff: date, *, provider: bool,
    allow_stale_provider: bool = False,
) -> bool:
    return (
        obs is not None
        and obs.amount.is_finite()
        and obs.business_date.replace(day=1) == cutoff.replace(day=1)
        and obs.business_date <= cutoff
        and (not provider or allow_stale_provider or (cutoff - obs.business_date).days <= MAX_PROVIDER_LAG)
    )


def _project(obs: Observation, amount: Decimal, method: str, reason=None) -> Projection:
    return Projection(amount, method, obs.amount, obs.business_date,
                      amount - obs.amount, reason)


def _linear(obs: Observation, cutoff: date, reason: str) -> Projection:
    days = monthrange(cutoff.year, cutoff.month)[1]
    return _project(obs, obs.amount * Decimal(days) / Decimal(obs.business_date.day),
                    "linear_mtd_pace", reason)


def forecast_source(
    cutoff: date,
    obs: Observation | None,
    history: Mapping[date, History],
    *,
    provider: bool = False,
    not_contracted: bool = False,
) -> Projection:
    """Candidate M2: exactly three preceding complete calendar months."""
    if not_contracted:
        if not provider or (obs is not None and obs.amount != ZERO):
            return _missing("inconsistent_contract_status")
        return Projection(ZERO, "not_contracted", ZERO, None, ZERO)
    if not _valid(obs, cutoff, provider=provider, allow_stale_provider=True):
        return _missing("missing_or_invalid_source")
    assert obs is not None
    days = monthrange(cutoff.year, cutoff.month)[1]
    if obs.business_date.day == days:
        return _project(obs, obs.amount, "complete_month")
    pending = []
    for month in preceding_months(cutoff):
        point = history.get(month)
        expected_day = min(obs.business_date.day, monthrange(month.year, month.month)[1])
        if (
            point is None
            or point.month != month
            or point.comparable_date != month.replace(day=expected_day)
            or not point.amount.is_finite()
            or not point.close.is_finite()
            or (expected_day == monthrange(month.year, month.month)[1]
                and point.amount != point.close)
        ):
            return _linear(obs, cutoff, "insufficient_verified_history")
        pending.append(point.close - point.amount)
    return _project(obs, obs.amount + median(pending), "remaining_median_3m")


def forecast_december_base(cutoff: date, obs: Observation | None, ratio: Decimal | None) -> Projection:
    """National December pace for Ultra only, never a target or provider input."""
    if cutoff.month != 12:
        raise ValueError("December policy requires a December cut")
    if not _valid(obs, cutoff, provider=False):
        return _missing("missing_or_invalid_source")
    assert obs is not None
    if obs.business_date.day == 31:
        return _project(obs, obs.amount, "complete_month")
    if ratio is None or not ratio.is_finite() or not ZERO < ratio <= Decimal(1):
        return _linear(obs, cutoff, "insufficient_verified_december_history")
    return _project(obs, obs.amount / ratio, "december_national_pace")


def forecast_legacy_components(
    cutoff: date,
    base: Observation | None,
    aggregators: Observation | None,
    historical_base_ratio: Decimal | None,
) -> dict[str, Projection]:
    """Corrected legacy comparison: base curve only on base, linear providers.

    The historical ratio must already pass the existing quality gates.
    Never apply the base ratio to provider revenue. No provider split assumed.
    """
    if not _valid(base, cutoff, provider=False):
        base_result = _missing("missing_or_invalid_base")
    else:
        assert base is not None
        if base.business_date.day == monthrange(cutoff.year, cutoff.month)[1]:
            base_result = _project(base, base.amount, "complete_month")
        elif (historical_base_ratio is not None
              and historical_base_ratio.is_finite()
              and historical_base_ratio > ZERO):
            base_result = _project(base, base.amount / historical_base_ratio,
                                   "historical_base_pace")
        else:
            base_result = _linear(base, cutoff, "insufficient_verified_history")
    if _valid(aggregators, cutoff, provider=True):
        assert aggregators is not None
        agg_result = _linear(aggregators, cutoff, "grouped_aggregators")
    else:
        agg_result = _missing("missing_or_invalid_aggregators")
    return {"ultra": base_result, "aggregators": agg_result}


def forecast_candidate(
    cutoff: date,
    observations: Mapping[str, Observation],
    histories: Mapping[str, Mapping[date, History]],
    *,
    grouped_aggregators: Observation | None,
    split_verified: bool,
    not_contracted: frozenset[str] = frozenset(),
) -> dict[str, Projection]:
    """Return mutually exclusive components; never count grouped and split twice.

    split_verified requires source IDs, completeness, cutoff provenance and
    reconciliation against the grouped Track amount, not only numerical equality.
    """
    if not not_contracted.issubset({"wellhub", "totalpass"}):
        raise ValueError("Unknown provider contract status")
    base = forecast_source(cutoff, observations.get("ultra"), histories.get("ultra", {}))
    result = {"ultra": base}
    providers = {}
    if split_verified:
        for source in SOURCES[1:]:
            providers[source] = forecast_source(
                cutoff, observations.get(source), histories.get(source, {}),
                provider=True, not_contracted=source in not_contracted,
            )
        if all(item.amount is not None for item in providers.values()):
            return {**result, **providers}
    if _valid(grouped_aggregators, cutoff, provider=True, allow_stale_provider=True):
        assert grouped_aggregators is not None
        result["aggregators"] = _linear(grouped_aggregators, cutoff, "split_not_verified")
        return result
    # Preserve verified available components only; no estimate for the missing part.
    if split_verified:
        return {**result, **providers}
    result["aggregators"] = _missing("missing_or_invalid_aggregators")
    return result


def provider_max_lag_days(cutoff: date, components: Mapping[str, Projection]) -> int | None:
    """Age of the oldest usable provider observation, not an availability gate."""
    ages = [
        (cutoff - value.business_date).days
        for key, value in components.items()
        if key in {"wellhub", "totalpass", "aggregators"}
        and value.amount is not None
        and value.business_date is not None
        and value.business_date.replace(day=1) == cutoff.replace(day=1)
        and value.business_date <= cutoff
    ]
    return max(ages, default=None)


def summarize(components: Mapping[str, Projection]) -> dict:
    """Partial amount explicitly separated from the complete projected close."""
    if "aggregators" in components and ({"wellhub", "totalpass"} & components.keys()):
        raise ValueError("Grouped and individual providers cannot coexist")
    if set(components) not in ({"ultra", "aggregators"}, set(SOURCES)):
        raise ValueError("Unexpected component set")
    amounts = [v.amount for v in components.values() if v.amount is not None]
    subtotal = sum(amounts, ZERO).quantize(CENT, rounding=ROUND_HALF_UP) if amounts else None
    complete = len(amounts) == len(components)
    return {"status": "available" if complete else "partial" if amounts else "unavailable",
            "projected_close": subtotal if complete else None,
            "covered_subtotal": subtotal, "components": dict(components)}
