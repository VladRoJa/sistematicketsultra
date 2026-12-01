from decimal import Decimal
from types import SimpleNamespace

from app.services.marketing_churn_eligibility import (
    classify_tariffs, debt_segment, build_potential_preview,
    resolve_tariff_classification, tariff_classification_evidence, KPI_POLICY,
)


def test_kpi_classification_is_conservative():
    assert classify_tariffs([
        (" mensual ", True), ("MENSUAL", True), ("Rewards", False),
        ("Mixta", True), ("MIXTA", False), ("invalid", None),
    ]) == {
        "MENSUAL": "ELIGIBLE", "REWARDS": "EXCLUDED",
        "MIXTA": "CONFLICT", "INVALID": "CONFLICT",
    }


def test_debt_segmentation():
    for value in (0, "0.00", Decimal("0")):
        assert debt_segment(value) == "A"
    for value in (1, "0.01", Decimal("0.0001")):
        assert debt_segment(value) == "B"
    for value in (None, True, "-1", "NaN", "Infinity", "invalid"):
        assert debt_segment(value) is None


def row(i, tariff="MENSUAL", balance=0, phone=None, branch="A"):
    return SimpleNamespace(
        id=i, sucursal_key=branch, pin=str(i), tarifa=tariff,
        id_socio=str(1000+i), nombre="Persona ficticia",
        telefono_digits=phone or f"686100{i:04d}", adeudo=balance,
    )


def test_preview_counts_and_fail_closed():
    rows = [
        row(1), row(2, balance=5), row(3, tariff="REWARDS"),
        row(4, tariff="UNKNOWN"), row(5, tariff="MIXTA"),
        row(6), row(7), row(8, balance=-1),
        row(9, phone="6860000000"),
        row(10, phone="526860000000", branch="B"),
        row(11, branch="C"),
    ]
    status = {r.id: "NOT_FOUND" for r in rows}
    status[6] = "ACTIVE_CONFIRMED"
    status.pop(7)
    result = build_potential_preview(
        rows, tariff_status=classify_tariffs([
            ("MENSUAL", True), ("REWARDS", False),
            ("MIXTA", False), ("MIXTA", True),
        ]), current_status=status, covered_branches={"A", "B"},
        active_member_ids=set(), blacklisted_phones=set(),
    )
    assert result["potential"] == 2
    assert result["dispatchable_count"] == 0
    assert result["send_authorized"] is False
    assert sum(result["counts"].values()) == len(rows)
    assert result["counts"] == {
        "ACTIVE_CONFIRMED": 1, "BRANCH_COVERAGE_UNVERIFIED": 1,
        "CURRENT_STATUS_UNVERIFIED": 1, "INVALID_DEBT": 1,
        "KPI_CONFLICT": 1, "KPI_EXCLUDED": 1, "KPI_UNCLASSIFIED": 1,
        "POTENTIAL_A": 1, "POTENTIAL_B": 1, "SHARED_PHONE": 2,
    }
    assert "6860000000" not in str(result)

def test_direct_id_cross_blacklist_and_duplicate_member():
    rows = [row(i) for i in range(1, 8)]
    rows[1].id_socio = None
    rows[4].id_socio = rows[3].id_socio
    rows[4].sucursal_key = "B"
    rows[5].nombre = None
    result = build_potential_preview(
        rows, tariff_status=classify_tariffs([("MENSUAL", True)]),
        current_status={r.id: "NOT_FOUND" for r in rows},
        covered_branches={"A", "B"},
        active_member_ids={rows[0].id_socio},
        blacklisted_phones={rows[2].telefono_digits},
    )
    assert result["counts"] == {
        "ACTIVE_CONFIRMED": 1, "AMBIGUOUS_MEMBER_EPISODES": 2,
        "BLACKLISTED_PHONE": 1, "MISSING_MEMBER_ID": 1,
        "MISSING_NAME": 1, "POTENTIAL_A": 1,
    }
    assert result["potential"] == 1
    assert result["send_authorized"] is False


def test_shared_phone_between_valid_id_and_unknown_id_blocks_both():
    rows = [row(1), row(2, phone="526861000001")]
    rows[1].id_socio = None
    result = build_potential_preview(
        rows, tariff_status=classify_tariffs([("MENSUAL", True)]),
        current_status={r.id: "NOT_FOUND" for r in rows},
        covered_branches={"A"}, active_member_ids=set(), blacklisted_phones=set(),
    )
    assert result["counts"] == {"MISSING_MEMBER_ID": 1, "SHARED_PHONE": 1}
    assert result["potential"] == 0

def test_current_day_fills_absent_tariffs_without_overriding_or_resolving_conflicts():
    prior = [("MENSUAL",True),("REWARD",False),("MIXTA",True),("MIXTA",False),
             ("CAMBIO",True),("DATO",None),("SOLO CIERRE",True)]
    current = [(" mensual ",True),("REWARD",False),("MIXTA",True),("CAMBIO",False),
               ("DATO",True),(" ESTUDIANTE SC ",True),("ESTUDIANTE SC",True),
               ("BONO",False),("NUEVA MIXTA",True),("NUEVA MIXTA",False),("NUEVA NULA",None)]
    status, source = resolve_tariff_classification(prior,current,fallback_allowed=True)
    assert status == {
        "MENSUAL":"ELIGIBLE","REWARD":"EXCLUDED","MIXTA":"CONFLICT",
        "CAMBIO":"CONFLICT","DATO":"CONFLICT","SOLO CIERRE":"ELIGIBLE",
        "ESTUDIANTE SC":"ELIGIBLE","BONO":"EXCLUDED","NUEVA MIXTA":"CONFLICT","NUEVA NULA":"CONFLICT",
    }
    assert source["MENSUAL"]=="PRIOR_MONTH" and source["SOLO CIERRE"]=="PRIOR_MONTH"
    assert source["ESTUDIANTE SC"]=="CURRENT_DAY" and source["CAMBIO"]=="CROSS_SOURCE_CONFLICT"
    evidence = tariff_classification_evidence(status,source,fallback_allowed=True)
    assert evidence["policy"]==KPI_POLICY
    assert evidence["current_day_tariffs"]=={
        "ESTUDIANTE SC":"ELIGIBLE","BONO":"EXCLUDED","NUEVA MIXTA":"CONFLICT","NUEVA NULA":"CONFLICT",
    }
    assert evidence["cross_source_conflicts"]==["CAMBIO","DATO","MIXTA"]
    assert tariff_classification_evidence(*resolve_tariff_classification(
        reversed(prior),reversed(current),fallback_allowed=True),fallback_allowed=True)==evidence
    disabled, disabled_source = resolve_tariff_classification(prior,current,fallback_allowed=False)
    assert "ESTUDIANTE SC" not in disabled and "BONO" not in disabled
    assert disabled["CAMBIO"]=="CONFLICT" and disabled["MENSUAL"]=="ELIGIBLE"
    assert tariff_classification_evidence(disabled,disabled_source,fallback_allowed=False)["classification_sha256"]!=evidence["classification_sha256"]


def test_current_only_tariffs_still_obey_all_recipient_filters():
    rows=[row(1,"NUEVA"),row(2,"NUEVA",balance=20),row(3,"NUEVA"),row(4,"NUEVA"),
          row(5,"BONO"),row(6,"DESCONOCIDA"),row(7,"MIXTA"),row(8,"NUEVA")]
    tariff_status,_=resolve_tariff_classification(
        [("MENSUAL",True)],[("NUEVA",True),("BONO",False),("MIXTA",True),("MIXTA",False)],
        fallback_allowed=True)
    result=build_potential_preview(rows,tariff_status=tariff_status,
        current_status={r.id:"NOT_FOUND" for r in rows},covered_branches={"A"},
        active_member_ids={rows[2].id_socio},blacklisted_phones={rows[3].telefono_digits})
    assert result["potential"]==3
    assert result["counts"]=={
        "ACTIVE_CONFIRMED":1,"BLACKLISTED_PHONE":1,"KPI_CONFLICT":1,
        "KPI_EXCLUDED":1,"KPI_UNCLASSIFIED":1,"POTENTIAL_A":2,"POTENTIAL_B":1,
    }
    assert not result["send_authorized"] and result["dispatchable_count"]==0
