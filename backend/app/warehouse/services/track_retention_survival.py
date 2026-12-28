"""MR-01 pure survival kernel; accepts verified episodes, never infers them.

Dates are business-local dates. An observed exit is the first inactive date.
Right censoring occurs on the first unobserved date. An anniversary on the
exit date is not retained. No database access, identity lookup or side effects.
"""
from __future__ import annotations

from calendar import monthrange
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Iterable

METHOD_VERSION = "mr01-km-calendar-v1"
MILESTONES = (1, 3, 6, 12, 18, 24)


def anniversary(start: date, months: int) -> date:
    if type(months) is not int or months < 0:
        raise ValueError("months must be a nonnegative integer")
    year, month0 = divmod(start.year * 12 + start.month - 1 + months, 12)
    month = month0 + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def tenure(start: date, end: date) -> Fraction:
    """Calendar months plus fraction of the next anniversary interval."""
    if end < start:
        raise ValueError("negative tenure")
    months = (end.year - start.year) * 12 + end.month - start.month
    if anniversary(start, months) > end:
        months -= 1
    left = anniversary(start, months)
    if end == left:
        return Fraction(months)
    right = anniversary(start, months + 1)
    return Fraction(months) + Fraction((end-left).days, (right-left).days)


@dataclass(frozen=True, slots=True)
class VerifiedEpisode:
    episode_key: str
    member_key: str
    start_date: date
    observed_through: date
    end_exclusive: date | None = None


@dataclass(frozen=True, slots=True)
class SurvivalPoint:
    months: int
    at_risk: int
    events_through: int
    censored_through: int
    survival: Fraction | None


@dataclass(frozen=True, slots=True)
class SurvivalResult:
    method_version: str
    episode_count: int
    member_count: int
    median_months: Fraction | None
    points: tuple[SurvivalPoint, ...]


def calculate_survival(
    episodes: Iterable[VerifiedEpisode], *, cutoff: date,
    milestones: Iterable[int] = MILESTONES,
) -> SurvivalResult:
    """Compute Kaplan-Meier for a caller-verified population.

    An event at t affects S(t); tied exits precede censoring. A censor at t
    is not evidence of presence at t. Do not extrapolate beyond observation
    support unless survival has already reached zero. Caller owns source
    eligibility/coverage; a nonempty result alone does not certify data.
    """
    horizons = tuple(milestones)
    if (any(type(m) is not int or m < 0 for m in horizons)
            or horizons != tuple(sorted(set(horizons)))):
        raise ValueError("milestones must be unique ascending nonnegative integers")
    events: Counter[Fraction] = Counter()
    censors: Counter[Fraction] = Counter()
    seen: set[str] = set()
    member_intervals: dict[str, list[tuple[date, date]]] = {}
    last_supported: Fraction | None = None
    for episode in episodes:
        if not episode.episode_key or not episode.member_key:
            raise ValueError("missing verified identity")
        if episode.episode_key in seen:
            raise ValueError("duplicate episode")
        seen.add(episode.episode_key)
        start = episode.start_date
        through = episode.observed_through
        end = episode.end_exclusive
        if not start <= through <= cutoff:
            raise ValueError("observation outside cutoff")
        if end is not None and not start < end <= through:
            raise ValueError("exit outside verified observation")
        stop = end if end is not None else through + timedelta(days=1)
        member_intervals.setdefault(episode.member_key, []).append((start, stop))
        t = tenure(start, stop)
        if end is not None:
            events[t] += 1
            support = t
        else:
            censors[t] += 1
            support = tenure(start, through)
        last_supported = support if last_supported is None else max(last_supported, support)
    for intervals in member_intervals.values():
        intervals.sort()
        if any(right[0] < left[1] for left, right in zip(intervals, intervals[1:])):
            raise ValueError("overlapping episodes for member")

    n = len(seen)
    remaining = n
    survival = Fraction(1)
    exits = censored = 0
    median = None
    times = sorted(events.keys() | censors.keys())
    index = 0
    points = []

    def advance(t: Fraction) -> None:
        nonlocal remaining, survival, exits, censored, median
        d, c = events[t], censors[t]
        if d:
            survival *= Fraction(remaining-d, remaining)
            if median is None and survival <= Fraction(1, 2):
                median = t
        exits += d
        censored += c
        remaining -= d+c

    for month in horizons:
        while index < len(times) and times[index] < month:
            advance(times[index])
            index += 1
        at_risk = remaining
        if index < len(times) and times[index] == month:
            advance(times[index])
            index += 1
        supported = n > 0 and (survival == 0 or (
            last_supported is not None and month <= last_supported))
        points.append(SurvivalPoint(month, at_risk, exits, censored,
                                    survival if supported else None))
    while index < len(times):
        advance(times[index])
        index += 1
    return SurvivalResult(METHOD_VERSION, n, len(member_intervals), median, tuple(points))


def conditional_quitting_risk(start: SurvivalPoint, end: SurvivalPoint) -> Fraction | None:
    """P(exit in (start, end] | survives start); never extrapolate."""
    if start.months >= end.months:
        raise ValueError("invalid interval")
    if start.survival is None or start.survival == 0 or end.survival is None:
        return None
    if end.survival > start.survival:
        raise ValueError("inconsistent survival points")
    return 1 - end.survival / start.survival
