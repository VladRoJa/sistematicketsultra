"""Deterministic courtesy/tour conversion selection. No database or provider writes."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

@dataclass(frozen=True)
class Visit:
    phone: str
    branch: str
    day: date

@dataclass(frozen=True)
class Purchase:
    phone: str
    day: date

@dataclass(frozen=True)
class Contact:
    phone: str
    evidence_id: str
    day: date | None
    status: str

@dataclass(frozen=True)
class Candidate:
    phone: str
    branch: str
    visit_day: date
    monthly_contacts: int

@dataclass(frozen=True)
class Selection:
    cutoff: date
    first_tuesday: bool
    candidates: tuple[Candidate, ...]
    excluded: dict[str, int]

def first_tuesday_of_month(day):
    first = day.replace(day=1)
    return first + timedelta(days=(1-first.weekday()) % 7)

def _phone_valid(phone):
    return isinstance(phone,str) and len(phone)==10 and phone.isascii() and phone.isdecimal()

def contact_exclusion(run_day, evidence):
    """Conservative shared limit for automatic and manual conversion sends."""
    unique={}
    for contact in evidence:
        previous=unique.get(contact.evidence_id)
        if previous is not None and previous!=contact:
            return "UNRESOLVED_CONTACT"
        unique[contact.evidence_id]=contact
    if any(c.status not in {"SUBMITTED","NOT_SENT"} or
           (c.status=="SUBMITTED" and (c.day is None or c.day>run_day)) for c in unique.values()):
        return "UNRESOLVED_CONTACT"
    submitted=[c for c in unique.values() if c.status=="SUBMITTED"]
    if sum(run_day.replace(day=1)<=c.day<=run_day for c in submitted)>=2:
        return "MONTHLY_LIMIT"
    if any(run_day-c.day<timedelta(days=7) for c in submitted):
        return "COOLDOWN"
    return None

def select_candidates(*, run_day, visits, purchases, active_phones, blacklisted_phones,
                      authorized_phones, contacts, allowed_branches,
                      sources_complete, history_complete):
    if run_day.weekday()!=1:
        raise ValueError("PASS_CONVERSION_NOT_TUESDAY")
    if not sources_complete or not history_complete or not allowed_branches:
        raise ValueError("PASS_CONVERSION_INCOMPLETE_EVIDENCE")
    cutoff=run_day-timedelta(days=1)
    month_start=run_day.replace(day=1)
    first=first_tuesday_of_month(run_day)
    visit_map=defaultdict(set)
    purchase_map=defaultdict(set)
    history=defaultdict(dict)
    excluded=Counter()
    for visit in visits:
        if not _phone_valid(visit.phone):
            excluded["INVALID_VISIT_PHONE"]+=1
            continue
        if visit.day<=cutoff:
            visit_map[visit.phone].add((visit.day,visit.branch))
    for purchase in purchases:
        if _phone_valid(purchase.phone) and purchase.day<=cutoff:
            purchase_map[purchase.phone].add(purchase.day)
    for contact in contacts:
        if not _phone_valid(contact.phone) or not contact.evidence_id:
            raise ValueError("PASS_CONVERSION_INVALID_HISTORY_IDENTITY")
        prior=history[contact.phone].get(contact.evidence_id)
        if prior is not None and prior!=contact:
            raise ValueError("PASS_CONVERSION_CONFLICTING_HISTORY")
        history[contact.phone][contact.evidence_id]=contact
    candidates=[]
    for phone,events in sorted(visit_map.items()):
        earliest=min(day for day,_ in events)
        latest=max(day for day,_ in events)
        branches={branch for day,branch in events if day==latest}
        evidence=history[phone].values()
        submitted=[c for c in evidence if c.status=="SUBMITTED" and c.day is not None]
        monthly=sum(month_start<=c.day<=run_day for c in submitted)
        reason=None
        if phone in blacklisted_phones:
            reason="BLACKLIST"
        elif phone not in authorized_phones:
            reason="NO_COMMERCIAL_CONSENT"
        elif phone in active_phones:
            reason="ACTIVE_MEMBER"
        elif any(day>=earliest for day in purchase_map[phone]):
            reason="PURCHASE_AFTER_VISIT"
        elif len(branches)!=1:
            reason="AMBIGUOUS_BRANCH"
        elif not branches.issubset(allowed_branches):
            reason="OUT_OF_SCOPE_BRANCH"
        elif blocked_reason:=contact_exclusion(run_day,evidence):
            reason=blocked_reason
        elif run_day!=first and latest<first and monthly==0:
            reason="OUTSIDE_WEEKLY_COHORT"
        if reason:
            excluded[reason]+=1
        else:
            candidates.append(Candidate(phone,next(iter(branches)),latest,monthly))
    return Selection(cutoff,run_day==first,tuple(candidates),dict(sorted(excluded.items())))
