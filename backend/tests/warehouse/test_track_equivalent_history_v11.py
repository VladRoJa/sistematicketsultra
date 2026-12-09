"""Synthetic v1.1 QA: temporal history, Decimal, coverage, ACL and revisions."""
from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from flask import Flask
import pytest

from app.warehouse.services import track_equivalent_config_service as config
from app.warehouse.services import track_equivalent_history_service as history
from app.warehouse.services import track_socios_equivalentes_service as equivalents


@pytest.fixture
def rules():
    return dict(version=1, categories=[
        dict(id=1, provider="wellhub", key="general", name="General", active=True, estimated=False),
        dict(id=2, provider="totalpass", key="estimated", name="Histórico estimado", active=True, estimated=True),
        dict(id=3, provider="totalpass", key="go", name="GO", active=True, estimated=False)],
        factors=[dict(category_id=c, effective_from="2025-01-01", version=1, divisor=d) for c, d in [(1, "10"), (2, "10"), (3, "12")]],
        assignments=[dict(branch=b, provider=p, category_id=c, effective_from=day, version=1)
                     for b in ("A", "B") for p, c, day in [("wellhub", 1, "2025-01-01"), ("totalpass", 2, "2025-01-01"), ("totalpass", 3, "2026-04-01")]])


def sources(day=date(2026, 4, 30), *, ultra_day=None):
    snap = SimpleNamespace(id=1, business_date=day, captured_at=datetime(2026, 4, 30, tzinfo=timezone.utc))
    ultra_day = ultra_day or day
    ultra = SimpleNamespace(id=3, business_date=ultra_day, captured_at=snap.captured_at)
    return dict(warnings=[], wellhub=dict(snapshots={day: snap}, visits={1: {"A": Decimal(4), "B": Decimal(4)}}),
                totalpass=dict(snapshots={day: snap}, visits={1: {"A": Decimal(0), "B": Decimal(0)}}),
                ultra=dict(snapshots={ultra_day: ultra}, visits={3: {"A": Decimal(100), "B": Decimal(100)}}))


@pytest.mark.parametrize("value,expected", [("120.49", 120), ("120.50", 120), ("120.51", 121), ("0.5", 0), ("1.500000000000000000000001", 2), ("0", 0)])
def test_decimal_presentation(value, expected):
    assert config.presented(Decimal(value)) == expected


@pytest.mark.parametrize("value", [0, -1, "NaN", "Infinity", "0.00001", "100000000", None, True, "x"])
def test_divisor_rejections(value):
    with pytest.raises(ValueError):
        config.positive_divisor(value)


def test_decimal_rule_history_and_same_date_revision(rules):
    assert config.positive_divisor("12.1250") == Decimal("12.1250")
    assert config.resolve_factor(rules, "A", "totalpass", date(2026, 3, 31))["estimated"]
    assert config.resolve_factor(rules, "A", "totalpass", date(2026, 4, 1))["divisor"] == 12
    change = dict(operation="factor", category_id=3, divisor="12.5", effective_from="2026-04-01", reason="Corrección acreditada")
    proposed, _ = config.propose(rules, change, {"A", "B"})
    assert config.resolve_factor(proposed, "A", "totalpass", date(2026, 4, 30))["divisor"] == Decimal("12.5")
    assert config.resolve_factor(proposed, "A", "totalpass", date(2026, 3, 31))["divisor"] == 10
    assert rules["version"] == 1 and len(rules["factors"]) == 3


def test_assignment_scope_atomic_validation_and_deactivation(rules):
    body = dict(operation="assignment", category_id=2, branches=["A", "UNAUTHORIZED"], effective_from="2026-05-01", reason="Corrección")
    original = deepcopy(rules)
    with pytest.raises(ValueError):
        config.propose(rules, body, {"A", "B"})
    assert rules == original
    body["branches"] = ["A"]
    proposed, _ = config.propose(rules, body, {"A", "B"})
    assert config.resolve_factor(proposed, "A", "totalpass", date(2026, 5, 1))["divisor"] == 10
    assert config.resolve_factor(proposed, "B", "totalpass", date(2026, 5, 1))["divisor"] == 12
    rules["categories"][1]["active"] = False
    with pytest.raises(ValueError):
        config.propose(rules, body, {"A", "B"})
    assert config.resolve_factor(rules, "A", "totalpass", date(2025, 12, 31))["divisor"] == 10


@pytest.mark.parametrize("day", ["2026-04-02", "2024-12-01", "bad"])
def test_monthly_only_effectivity(day):
    with pytest.raises(ValueError):
        config.month_start(day)


def _branches():
    return [SimpleNamespace(sucursal_canon=b, track_label=b, display_order=i, is_track_active=True) for i, b in [(1, "A"), (22, "B")]]


def _point(report, canon, month=4):
    row = next(r for r in report["data"] if r["branch"]["sucursal_canon"] == canon)
    return next(y for y in row["series"] if y["year"] == 2026)["months"][month-1]


def test_consolidation_uses_original_decimals_and_authorized_members(rules):
    result = history.build_equivalent_overlay(end_month="2026-04", current_business_date=None, branches=_branches(), config=rules, bundle=sources())
    assert result["years"] == [2026]
    assert _point(result, "A")["socios_activos_cierre_mes"] == 100
    assert _point(result, "B")["socios_activos_cierre_mes"] == 100
    assert _point(result, "TOTAL_ULTRA")["socios_activos_cierre_mes"] == 201
    assert _point(result, "TOTAL_ULTRA")["coverage"] == dict(observed=2, expected=2, closed=True)
    limited = history.build_equivalent_overlay(end_month="2026-04", current_business_date=None, branches=_branches()[:1], config=rules, bundle=sources())
    assert _point(limited, "TOTAL_ULTRA")["socios_activos_cierre_mes"] == 100
    assert not any(r["branch"]["sucursal_canon"] == "B" for r in limited["data"])


def test_missing_components_never_become_zero_or_complete_total(rules):
    bundle = sources()
    del bundle["totalpass"]["visits"][1]["B"]
    result = history.build_equivalent_overlay(end_month="2026-04", current_business_date=None, branches=_branches(), config=rules, bundle=bundle)
    assert _point(result, "B")["socios_activos_cierre_mes"] is None
    total = _point(result, "TOTAL_ULTRA")
    assert total["socios_activos_cierre_mes"] is None
    assert total["coverage"]["observed"] == 1 and total["estado"] == "parcial"


def test_common_cutoff_and_ultra_compatibility(rules):
    bundle = sources(day=date(2026, 4, 29), ultra_day=date(2026, 4, 30))
    values, metadata = history.period_values(bundle, rules, date(2026, 4, 30), {"A"})
    assert metadata["fecha_corte"] == "2026-04-29"
    assert values["A"]["raw"]["agregadoras"] == Decimal("0.4")
    assert values["A"]["raw"]["totales"] is None
    result = history.build_equivalent_overlay(end_month="2026-04", current_business_date=None, branches=_branches(), metric="agregadoras", config=rules, bundle=bundle)
    point = _point(result, "A")
    assert point["estado"] == "parcial" and point["is_provisional"]
    assert not point["coverage"]["closed"]
    assert result["coverage"]["resolved_snapshots_count"] == 0
    assert _point(result, "A", 3)["socios_activos_cierre_mes"] is None


def test_no_implicit_factor_and_track_parity(rules):
    bundle = sources()
    rules["assignments"] = [r for r in rules["assignments"] if r["provider"] != "totalpass"]
    report = equivalents.project_equivalents(bundle, rules, date(2026, 4, 30))
    assert report["por_sucursal"]["A"]["estado"] == "sin_configuracion"
    assert report["por_sucursal"]["A"]["socios_agregadoras_eq"] is None


def test_flag_off_is_default():
    app = Flask(__name__)
    with app.app_context():
        assert not config.enabled()

@pytest.mark.parametrize("presale", [None, Decimal("293")])
def test_unopened_branch_does_not_invalidate_operating_consolidation(rules, presale):
    bundle = sources()
    bundle["opening_dates"] = {"B": date(2026, 5, 1)}
    for provider in ("wellhub", "totalpass"):
        del bundle[provider]["visits"][1]["B"]
    bundle["ultra"]["visits"][3]["B"] = presale
    for metric in ("agregadoras", "totales"):
        report = history.build_equivalent_overlay(end_month="2026-04", current_business_date=None,
            branches=_branches(), metric=metric, config=rules, bundle=bundle)
        unopened = _point(report, "B")
        assert unopened["estado"] == "no_aplica"
        assert unopened["metrics"]["ultra"] == config.presented(presale)
        assert unopened["socios_activos_cierre_mes"] is None
        total = _point(report, "TOTAL_ULTRA")
        assert total["coverage"] == dict(observed=1, expected=1, closed=True)
        assert total["socios_activos_cierre_mes"] == (100 if metric == "totales" else 0)


def test_opening_date_or_conflicting_provider_row_does_not_hide_missingness(rules):
    bundle = sources()
    del bundle["totalpass"]["visits"][1]["B"]
    bundle["wellhub"]["visits"][1]["B"] = None
    bundle["opening_dates"] = {"B": date(2026, 5, 1)}
    values, _ = history.period_values(bundle, rules, date(2026, 4, 30), {"B"})
    assert values["B"]["estado"] != "no_aplica"
    del bundle["wellhub"]["visits"][1]["B"]
    bundle["opening_dates"]["B"] = date(2026, 4, 30)
    values, _ = history.period_values(bundle, rules, date(2026, 4, 30), {"B"})
    assert values["B"]["estado"] != "no_aplica"


def test_legacy_confirmed_operating_month_and_actual_date_precedence(rules):
    bundle = sources()
    for provider in ("wellhub", "totalpass"):
        del bundle[provider]["visits"][1]["B"]
    bundle["operating_months"] = {"B": date(2026, 5, 1)}
    values, _ = history.period_values(bundle, rules, date(2026, 4, 30), {"B"})
    assert values["B"]["estado"] == "no_aplica"
    assert values["B"]["raw"]["ultra"] == Decimal(100)
    bundle["opening_dates"] = {"B": date(2026, 4, 1)}
    values, _ = history.period_values(bundle, rules, date(2026, 4, 30), {"B"})
    assert values["B"]["estado"] != "no_aplica"
    bundle["opening_dates"] = {}
    bundle["operating_months"]["B"] = date(2026, 4, 1)
    values, _ = history.period_values(bundle, rules, date(2026, 4, 30), {"B"})
    assert values["B"]["estado"] != "no_aplica"
