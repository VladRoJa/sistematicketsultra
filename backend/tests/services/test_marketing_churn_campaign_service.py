from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
import csv
import io

import pytest

from app.services.marketing_churn_campaign_service import (
    ChurnCampaignConflict, _link_frozen_contacts, build_churn_import,
)
from app.services.marketing_churn_contact_evidence import classify_cohort_evidence
from app.services.marketing_churn_eligibility import ChurnCandidate
from app.services.marketing_churn_weekly_plan import PlannedContact

DAY = date(2026, 11, 30)


def entry(i=1, member="1001", segment="A"):
    return PlannedContact(ChurnCandidate(i, member, "A", segment), 1)


def episode(i=1, member="1001", phone="6861000001", balance=0):
    return NS(id=i, id_socio=member, sucursal_key="A", sucursal_raw="A",
              fecha_vencimiento_date=date(2026,11,29), adeudo=balance,
              telefono_digits=phone, nombre="Persona, prueba", pin=str(i), tarifa="MENSUAL")


def test_import_uses_exact_ids_and_validates_current_segment():
    payload, expected = build_churn_import(day=DAY, branch_key="A", stage="A1",
        planned=[entry()], episodes=[episode()])
    row = list(csv.DictReader(io.StringIO(payload.decode())))[0]
    assert row["id_socio"] == "1001" and row["pin"] == "1"
    assert row["nombre"] == "Persona, prueba"
    assert expected["1001"][1] == "6861000001"
    for invalid in [episode(member="9999"), episode(balance=1), episode(phone="invalid")]:
        with pytest.raises(ChurnCampaignConflict):
            build_churn_import(day=DAY, branch_key="A", stage="A1",
                planned=[entry()], episodes=[invalid])
    with pytest.raises(ChurnCampaignConflict):
        build_churn_import(day=DAY, branch_key="A", stage="A1",
            planned=[entry(), entry(2,"1002")], episodes=[episode(),episode(2,"1002")])


def test_frozen_contact_link_fails_closed_if_importer_excludes_member():
    added = []
    session = NS(add=added.append)
    recipient = NS(id=201, member_id="1001", phone_mx10="6861000001")
    campaign = NS(id=101, recipients=[recipient])
    expected = {"1001": (entry(), "6861000001")}
    _link_frozen_contacts(session, campaign, day=DAY, expected=expected)
    assert recipient.socios_vencidos_cartera_id == 1
    assert len(added) == 1 and added[0].status == "LINKED"
    assert added[0].campaign_id == 101 and added[0].recipient_id == 201
    campaign.recipients = []
    with pytest.raises(ChurnCampaignConflict):
        _link_frozen_contacts(session, campaign, day=DAY, expected=expected)


def evidence():
    campaign=NS(id=101,source="EXCEL_IMPORT",name="RECUPERACION CHURN - 2026-11-30 - A - A1",
        audience_definition_json={"source_metadata":{
            "automation_job":"reports.churn_mensual_iventas", "business_date":"2026-11-30",
            "isolated_branch_key":"A", "churn_stage":"A1", "template_id_at_freeze":18,
            "template_name_at_freeze":"churn_sin_adeudo_01"}})
    contact=NS(business_date=DAY,segment="A",stage=1,campaign_id=101,
               recipient_id=201,member_id="1001",episode_id=1)
    recipient=NS(id=201,campaign_id=101,member_id="1001",socios_vencidos_cartera_id=1,
                 phone_mx10="6861000001")
    batch=NS(campaign_v2_id=101,sucursal_canon="A",template_id=18,recipient_count=1,
        status="SUBMITTED",provider_campaign_id="accepted",submitted_at=datetime.now(timezone.utc),
        template_name="churn_sin_adeudo_01",provider_channel_id="channel",
        request_snapshot_json={"template_name":"churn_sin_adeudo_01","provider_channel_id":"channel",
                               "leads":[{"phone":"526861000001"}]})
    return dict(campaign=campaign,contacts=[contact],recipients=[recipient],batches=[batch])


def test_only_exact_accepted_batch_advances_sequence():
    assert classify_cohort_evidence(**evidence()) == "SUBMITTED"
    for status in ("READY","SUBMITTING","HELD"):
        args=evidence();args["batches"][0].status=status
        assert classify_cohort_evidence(**args) == "LINKED"
    for status in ("PROVIDER_ERROR","RECONCILIATION_REQUIRED","SCHEDULED"):
        args=evidence();args["batches"][0].status=status
        assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"
    for key,value in (("provider_campaign_id",None),("recipient_count",2),
                      ("submitted_at",None),("template_id",19),("sucursal_canon","B"),
                      ("template_name","another_template")):
        args=evidence();setattr(args["batches"][0],key,value)
        assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"
    args=evidence();args["batches"][0].request_snapshot_json["leads"]=[{"phone":"6861000002"}]
    assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"
    args=evidence();args["recipients"][0].member_id="9999"
    assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"
    args=evidence();args["batches"]=[]
    assert classify_cohort_evidence(**args) == "LINKED"

def test_common_outbound_gate_blocks_churn_even_with_legacy_or_manual_entrypoint():
    from app.services.marketing_campaign_v2_contact_gate_service import (
        CampaignV2ContactGateConflict, verify_outbound_contact_admission,
    )
    args = evidence()
    campaign = args["campaign"]
    campaign.source = "EXCEL_IMPORT"
    child = args["batches"][0]
    session = NS(get=lambda *a: campaign)
    with pytest.raises(CampaignV2ContactGateConflict, match="Churn mensual"):
        verify_outbound_contact_admission(child=child, session=session)
    campaign.audience_definition_json = {}
    with pytest.raises(CampaignV2ContactGateConflict, match="Churn mensual"):
        verify_outbound_contact_admission(child=child, session=session)


def test_pilot_import_only_explicit_non_monday_first_stage():
    day = date(2026,12,3)
    row = episode()
    row.fecha_vencimiento_date = date(2026,12,1)
    args = dict(day=day, branch_key="A", stage="A1", planned=[entry()], episodes=[row])
    with pytest.raises(ChurnCampaignConflict):
        build_churn_import(**args)
    assert build_churn_import(**args, pilot=True)[1]["1001"][1] == "6861000001"
    with pytest.raises(ChurnCampaignConflict):
        build_churn_import(**{**args, "stage":"A2"}, pilot=True)


def test_recovery_selection_excludes_reactivated_and_preserves_stage():
    from app.services.marketing_churn_recovery import _selection_reason
    from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY
    row = NS(status="LINKED", business_date=DAY, member_id="1001",
             episode_id=1, segment="A", branch_key="A", stage=1)
    args = dict(contact=row, recipient=NS(phone_mx10="6861000001"),
                candidate=entry().candidate, episode=episode(),
                pause=NS(member_ids=frozenset()), prior=[], day=DAY,
                settings=NS(cadence=CADENCE_LAST_MONDAY))
    assert _selection_reason(**args) == "ELIGIBLE"
    assert _selection_reason(**{**args, "candidate": None}) == "NO_LONGER_ELIGIBLE"
    assert _selection_reason(**{**args, "pause": NS(member_ids=frozenset({"1001"}))}) == "PAUSE_EXCLUDED"
    assert _selection_reason(**{**args, "candidate": entry(segment="B").candidate}) == "COHORT_CHANGED"


def test_recovery_transfers_single_reservation_and_audits_original_link():
    from app.services.marketing_churn_recovery import _transfer_reservations, RecoveryBlocked
    c = NS(id=3, member_id="1001", campaign_id=101, recipient_id=201, status="LINKED")
    excluded = NS(id=4, member_id="1002", campaign_id=101, recipient_id=202, status="LINKED")
    row = NS(id=301, member_id="1001", phone_mx10="6861000001")
    recovered = NS(id=102, recipients=[row])
    args = dict(selected=[(c, entry())], excluded=[(excluded, "NO_LONGER_ELIGIBLE")],
                expected_rows={"1001": (entry(), "6861000001")}, recovered=recovered)
    row.phone_mx10 = "6861000002"
    with pytest.raises(RecoveryBlocked):
        _transfer_reservations(**args)
    assert c.campaign_id == 101 and excluded.status == "LINKED"
    row.phone_mx10 = "6861000001"
    assert _transfer_reservations(**args) == [
        {"contact_id": 3, "original_recipient_id": 201, "recovered_recipient_id": 301}]
    assert (c.campaign_id, c.recipient_id, c.status) == (102, 301, "LINKED")
    assert row.socios_vencidos_cartera_id == 1
    assert excluded.status == "NOT_SENT" and excluded.recipient_id == 202


def test_recovered_campaign_acceptance_requires_derived_identity():
    from app.services.marketing_churn_campaign_service import churn_campaign_name
    args = evidence()
    meta = args["campaign"].audience_definition_json["source_metadata"]
    meta["churn_recovery"] = {"source_campaign_id": 99, "source_job_id": 56}
    assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"
    args["campaign"].name = churn_campaign_name(meta)
    assert classify_cohort_evidence(**args) == "SUBMITTED"
    meta["churn_recovery"]["source_job_id"] = "invalid"
    assert classify_cohort_evidence(**args) == "REVIEW_REQUIRED"


def test_worker_preserves_only_known_churn_block_reason():
    from app.services.marketing_campaign_v2_background_worker_service import _governed_reason
    from app.services.marketing_campaign_v2_governed_dispatch_service import GovernedDispatchConflict
    from app.services.marketing_churn_operational_gates import ChurnOperationalBlocked
    exc = GovernedDispatchConflict("generic")
    exc.__cause__ = ChurnOperationalBlocked("MONTHLY_EXPIRED_SNAPSHOT_CHANGED")
    assert _governed_reason(exc) == "MONTHLY_EXPIRED_SNAPSHOT_CHANGED"
    exc.__cause__ = ChurnOperationalBlocked("untrusted arbitrary text")
    assert _governed_reason(exc) == "GOVERNED_DISPATCH_CONFLICT"


def _observation_recovery_fixture():
    from app.services.automation_control.churn_observation_service import JOB_KEY
    identity = {"source_campaign_id": 101, "source_job_id": 81}
    meta = {"automation_job": JOB_KEY, "business_date": "2026-11-30",
            "isolated_branch_key": "A", "churn_stage": "A1"}
    original = NS(id=101, audience_definition_json={"source_metadata": meta})
    replacement = NS(id=102, audience_definition_json={"source_metadata": {
        **meta, "churn_recovery": identity, "churn_sources": {"churn_run_id": 501}}})
    audit = NS(id=501, details={"recovery": identity, "status": "STARTED",
        "recovered_campaign_id": 102,
        "transferred": [{"contact_id": 1, "original_recipient_id": 201, "recovered_recipient_id": 301}],
        "excluded": [{"contact_id": 2, "recipient_id": 202, "reason": "NO_LONGER_ELIGIBLE"}]})
    return dict(original=original, recovered=replacement, audit=audit,
        jobs={101: [NS(id=81, status="STOPPED", stop_reason_code="NO_ATTEMPT_VERIFIED",
                       last_accepted_child_id=None)]},
        batches={101: [NS(status="READY", submit_started_at=None, submitted_at=None,
                         provider_campaign_id=None, submitted_by_user_id=None,
                         error_code=None, support_ref=None, provider_response_json=None,
                         retry_history_json=None, retry_attempt_count=0, recipient_count=2)]},
        contacts={101: [NS(id=2, member_id="1002", status="NOT_SENT", recipient_id=202)],
                  102: [NS(id=1, member_id="1001", status="SUBMITTED", recipient_id=301)]},
        recipients={101: [NS(id=201, member_id="1001"), NS(id=202, member_id="1002")],
                    102: [NS(id=301, member_id="1001")]})


def test_observation_recognizes_exact_recovery_and_exclusions():
    from app.services.automation_control.churn_observation_service import _linked_recovery
    data = _observation_recovery_fixture()
    assert _linked_recovery(**data) == ("REPLACED", data["contacts"][102], 1)


def test_observation_recovery_rejects_incomplete_transfer_or_original_attempt():
    from app.services.automation_control.churn_observation_service import _linked_recovery
    data = _observation_recovery_fixture()
    data["audit"].details["excluded"] = []
    assert _linked_recovery(**data) is None
    data = _observation_recovery_fixture()
    data["batches"][101][0].submit_started_at = datetime.now(timezone.utc)
    assert _linked_recovery(**data) is None
    data = _observation_recovery_fixture()
    data["recovered"].audience_definition_json["source_metadata"]["churn_sources"]["churn_run_id"] = 999
    assert _linked_recovery(**data) is None
    data = _observation_recovery_fixture()
    data["contacts"][102][0].member_id = "different"
    assert _linked_recovery(**data) is None


def test_observation_recognizes_governed_no_eligible_recovery():
    from app.services.automation_control.churn_observation_service import _linked_recovery
    data = _observation_recovery_fixture()
    data["recovered"] = None
    data["audit"].details.update(status="NO_ELIGIBLE", recovered_campaign_id=None, transferred=[])
    data["audit"].details["excluded"].append({"contact_id": 1, "recipient_id": 201,
                                               "reason": "NO_LONGER_ELIGIBLE"})
    data["contacts"][101].append(NS(id=1, member_id="1001", status="NOT_SENT", recipient_id=201))
    assert _linked_recovery(**data) == ("EXCLUDED", [], 2)


@pytest.mark.parametrize("replacement_evidence,job_status,expected", [
    ("SUBMITTED", "COMPLETED", "COMPLETED"),
    ("LINKED", "QUEUED", "RUNNING"),
    ("NOT_SENT", "REVIEW_REQUIRED", "PARTIAL"),
    ("REVIEW_REQUIRED", "COMPLETED", "PARTIAL"),
])
def test_observation_counts_only_replacement_provider_evidence(monkeypatch, replacement_evidence, job_status, expected):
    from app.services.automation_control import churn_observation_service as obs
    from app.services import marketing_churn_contact_evidence as evidence
    data = _observation_recovery_fixture()
    original, recovered, audit = data["original"], data["recovered"], data["audit"]
    audit.details["business_date"] = "2026-11-30"
    start = NS(id=500, details={"business_date": "2026-11-30", "mode": "SEND"},
               created_at=datetime.now(timezone.utc))
    final = NS(details={"status": "QUEUE_PHASE_FINISHED", "counts": {"cohorts": 1}},
               created_at=start.created_at)
    data["batches"][102] = [NS(campaign_v2_id=102, submitted_at=start.created_at)]
    data["jobs"][102] = [NS(id=82, campaign_v2_id=102, status=job_status)]
    for cid, rows in data["batches"].items():
        for row in rows:
            row.campaign_v2_id = cid
    for cid, rows in data["jobs"].items():
        for row in rows:
            row.campaign_v2_id = cid
    for mapping in (data["contacts"], data["recipients"]):
        for cid, rows in mapping.items():
            for row in rows:
                row.campaign_id = cid

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter(self, *args): return self
        def order_by(self, *args): return self
        def all(self): return self.rows
        def first(self): return next(iter(self.rows), None)

    responses = iter([[final], [original], [audit], [recovered],
                      sum(data["contacts"].values(), []), sum(data["recipients"].values(), []),
                      sum(data["batches"].values(), []), sum(data["jobs"].values(), []), []])
    session = NS(query=lambda *args: Query(next(responses)))
    def classify(**kwargs):
        assert kwargs["campaign"].id == 102
        return replacement_evidence
    monkeypatch.setattr(evidence, "classify_cohort_evidence", classify)
    result = obs._read_start(start, session)
    assert result["status_raw"] == expected
    assert result["counts"]["cohorts_frozen"] == 1
    assert result["counts"]["recipients_recovery_excluded"] == 1
    assert result["counts"].get("recipients_submitted", 0) == (1 if expected == "COMPLETED" else 0)
    assert result["counts"].get("cohorts_recovered", 0) == (1 if expected == "COMPLETED" else 0)


def _omission_fixture():
    from app.services.marketing_churn_cohort_omission import omission_details
    start = NS(id=11, performed_by_user_id=47, created_at=datetime.now(timezone.utc),
               details={"business_date": "2026-12-28", "mode": "SEND", "status": "STARTED"})
    cohort = NS(id=12, performed_by_user_id=47, created_at=start.created_at,
                details={"status": "COHORT", "start_run_id": 11,
                         "cohort": {"branch": "INDEPENDENCIA", "stage": "B3", "recipients": 20,
                                    "status": "TEMPLATE_APPROVAL_UNVERIFIED"}})
    final = NS(id=13, created_at=start.created_at,
               details={"status": "QUEUE_PHASE_FINISHED", "counts": {"cohorts": 1}})
    decision = NS(id=14, performed_by_user_id=47, created_at=start.created_at,
                  details=omission_details(start, cohort))
    return start, cohort, final, decision


def test_omission_requires_unfrozen_exact_cohort_and_authorized_operator():
    from app.services.marketing_churn_cohort_omission import valid_omission
    start, cohort, final, decision = _omission_fixture()
    assert valid_omission(start, cohort, [decision], [])
    assert not valid_omission(start, cohort, [], [])
    assert not valid_omission(start, cohort, [decision, decision], [])
    existing = NS(audience_definition_json={"source_metadata": {
        "isolated_branch_key": "INDEPENDENCIA", "churn_stage": "B3"}})
    assert not valid_omission(start, cohort, [decision], [existing])
    decision.performed_by_user_id = 48
    assert not valid_omission(start, cohort, [decision], [])
    decision.performed_by_user_id = 47
    decision.details["cohort"]["recipients"] = 19
    assert not valid_omission(start, cohort, [decision], [])
    start, cohort, final, decision = _omission_fixture()
    cohort.details["cohort"]["campaign_id"] = 99
    assert not valid_omission(start, cohort, [decision], [])


@pytest.mark.parametrize("decision_state,expected", [
    ("missing", "PARTIAL"), ("valid", "COMPLETED"), ("wrong_actor", "PARTIAL"),
])
def test_observation_omission_resolves_only_the_incidence_without_counting_acceptance(decision_state, expected):
    from app.services.automation_control.churn_observation_service import _read_start
    start, cohort, final, decision = _omission_fixture()
    rows = [cohort, final]
    if decision_state != "missing":
        if decision_state == "wrong_actor":
            decision.performed_by_user_id = 48
        rows.append(decision)

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter(self, *args): return self
        def order_by(self, *args): return self
        def all(self): return self.rows

    answers = iter([rows, []])
    result = _read_start(start, NS(query=lambda *args: Query(next(answers))))
    assert result["status_raw"] == expected
    assert result["counts"].get("recipients_submitted", 0) == 0
    assert result["counts"].get("recipients_omitted_authorized", 0) == (20 if expected == "COMPLETED" else 0)
    assert result["counts"]["cohorts_blocked"] == (0 if expected == "COMPLETED" else 1)
