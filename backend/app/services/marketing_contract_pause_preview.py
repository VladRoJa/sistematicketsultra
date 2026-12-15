"""Conservative pause evidence evaluation, without treating absence as authorization."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable
import hashlib
import re

from app.warehouse.services.contratos_pausados_parser import PauseReport


def normalize_pause_identity(value) -> str | None:
    if type(value) not in (str, int):
        return None
    value = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,64}", value) or not int(value):
        return None
    return str(int(value))


def identity_digest(member_ids: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(sorted(set(member_ids))).encode("ascii")).hexdigest()


def pause_decision(member_id, reported: frozenset[str]) -> str:
    member = normalize_pause_identity(member_id)
    if member is None:
        return "CONTRACT_PAUSE_IDENTITY_UNKNOWN"
    if member in reported:
        return "CONTRACT_PAUSED_REPORTED"
    return "NOT_REPORTED"


@dataclass(frozen=True, slots=True)
class PausePreview:
    checked_count: int
    held_count: int
    unknown_count: int
    not_reported_count: int


def preview_pause_holds(member_ids: Iterable[str | int | None], report: PauseReport) -> PausePreview:
    """Counts on the input audience, not unique members or certified statuses."""
    reported = report.reported_member_ids
    total = held = unknown = not_reported = 0
    for value in member_ids:
        total += 1
        decision = pause_decision(value, reported)
        if decision == "CONTRACT_PAUSE_IDENTITY_UNKNOWN":
            unknown += 1
        elif decision == "CONTRACT_PAUSED_REPORTED":
            held += 1
        else:
            not_reported += 1
    return PausePreview(total, held, unknown, not_reported)
