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
