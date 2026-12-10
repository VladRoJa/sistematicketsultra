from datetime import date
import pytest
from app.services.marketing_pass_conversion_policy import Contact, Purchase, Visit, select_candidates

P,Q,R="6861234567","6861234568","6861234569"
D=date.fromisoformat

def run(day="2027-01-05",**kw):
    args=dict(run_day=D(day),visits=[Visit(P,"A",D("2026-12-20"))],purchases=[],
              active_phones=set(),blacklisted_phones=set(),authorized_phones={P,Q,R},
              contacts=[],allowed_branches={"A","B"},sources_complete=True,history_complete=True)
    args.update(kw)
    return select_candidates(**args)

def test_historical_first_tuesday():
    r=run(visits=[Visit(P,"A",D("2024-01-01")),Visit(Q,"B",D("2027-01-05"))])
    assert r.first_tuesday and [c.phone for c in r.candidates]==[P]

def test_weekly_new_and_followup():
    r=run("2027-01-12",visits=[Visit(P,"A",D("2026-12-20")),Visit(Q,"B",D("2027-01-06")),Visit(R,"A",D("2026-12-01"))],
          contacts=[Contact(P,"manual",D("2027-01-05"),"SUBMITTED")])
    assert [(c.phone,c.monthly_contacts) for c in r.candidates]==[(P,1),(Q,0)]

def test_two_and_duplicate_evidence():
    a=Contact(P,"manual",D("2027-01-05"),"SUBMITTED")
    b=Contact(P,"auto",D("2027-01-12"),"SUBMITTED")
    assert run("2027-01-19",contacts=[a,a,b]).excluded=={"MONTHLY_LIMIT":1}
    assert run("2027-01-12",contacts=[a,a]).candidates[0].monthly_contacts==1

@pytest.mark.parametrize("kw,reason",[
    ({"active_phones":{P}},"ACTIVE_MEMBER"),
    ({"blacklisted_phones":{P}},"BLACKLIST"),
    ({"authorized_phones":set()},"NO_COMMERCIAL_CONSENT"),
    ({"purchases":[Purchase(P,D("2026-12-20"))]},"PURCHASE_AFTER_VISIT"),
    ({"contacts":[Contact(P,"uncertain",None,"UNKNOWN")]},"UNRESOLVED_CONTACT"),
    ({"contacts":[Contact(P,"future",D("2027-01-06"),"SUBMITTED")]},"UNRESOLVED_CONTACT"),
    ({"contacts":[Contact(P,"dec",D("2026-12-31"),"SUBMITTED")]},"COOLDOWN"),
    ({"visits":[Visit(P,"A",D("2026-12-20")),Visit(P,"B",D("2026-12-20"))]},"AMBIGUOUS_BRANCH"),
])
def test_exclusions(kw,reason):
    assert run(**kw).excluded=={reason:1}

@pytest.mark.parametrize("kw",[{"sources_complete":False},{"history_complete":False},{"allowed_branches":set()}])
def test_fail_closed(kw):
    with pytest.raises(ValueError):
        run(**kw)

def test_non_tuesday():
    with pytest.raises(ValueError):
        run("2027-01-06")
