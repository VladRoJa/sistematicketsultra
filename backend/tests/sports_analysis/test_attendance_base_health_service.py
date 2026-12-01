from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from sqlalchemy.dialects import postgresql

from app.sports_analysis import (
    attendance_base_health_service as health,
)
from app.sports_analysis.attendance_access import (
    SportsAnalysisScope,
)
from app.sports_analysis.attendance_query_service import (
    SportsAnalysisValidationError,
)


def _scope() -> SportsAnalysisScope:
    return SportsAnalysisScope(
        role="ADMINISTRADOR",
        is_global=True,
        allowed_branch_ids=(1, 2, 3),
        fixed_branch_id=None,
    )


def _member(
    id_socio: str,
    *,
    branch_id: int = 1,
    branch_name: str = "Sucursal Uno",
    name: str | None = None,
    member_since: date | None = date(2026, 1, 1),
    expiration_date: date = date(2026, 12, 31),
    applies_kpi: bool = True,
    tariff: str | None = None,
    phone: str | None = None,
) -> health._EligibleMember:
    return health._EligibleMember(
        id_socio=id_socio,
        pin=f"PIN-{id_socio}",
        name=name or f"Socio {id_socio}",
        branch_id=branch_id,
        branch_name=branch_name,
        member_since=member_since,
        expiration_date=expiration_date,
        snapshot_date=date(2026, 9, 25),
        applies_kpi=applies_kpi,
        tariff=tariff,
        phone=phone,
    )


def _state() -> health._BaseHealthState:
    return health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
            "200": _member(
                "200",
                branch_id=2,
                branch_name="Sucursal Dos",
            ),
            "300": _member("300"),
            "400": _member("400"),
        },
        visited_member_ids=frozenset(
            {"100", "300", "999"}
        ),
        snapshot_dates=(
            date(2026, 9, 1),
            date(2026, 9, 25),
        ),
        total_visits_checked=100,
        resolved_visits=96,
    )


def test_base_health_utilization_uses_eligible_members(
    monkeypatch,
):
    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            _state(),
            (1, 2),
        ),
    )

    result = health.attendance_base_health(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
    )

    assert result["summary"] == {
        "eligible_members": 4,
        "members_with_visit": 2,
        "members_without_visit": 2,
        "utilization_pct": 50.0,
        "without_visit_pct": 50.0,
        "frequency_avg_per_week": 0.0,
        "frequency_median_per_week": 0.0,
        "members_14_plus_days_without_visit": 0,
        "follow_up_members": 4,
        "members_less_than_one_visit_per_week": 0,
    }
    assert (
        result["source"]["identity_coverage_pct"]
        == 96.0
    )
    assert result["source"]["snapshot_count"] == 2
    assert (
        result["filters"]["attendance_type"]
        == "SOCIO"
    )


def test_base_health_ignores_resolved_visits_outside_base(
    monkeypatch,
):
    state = _state()
    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1, 2),
        ),
    )

    result = health.attendance_base_health(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=1,
        region_key=None,
    )

    assert result["summary"]["members_with_visit"] == 2
    assert result["summary"]["eligible_members"] == 4


def test_base_health_empty_source_is_safe(
    monkeypatch,
):
    empty = health._BaseHealthState(
        eligible_members={},
        visited_member_ids=frozenset(),
        snapshot_dates=(),
        total_visits_checked=0,
        resolved_visits=0,
    )
    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            empty,
            (1,),
        ),
    )

    result = health.attendance_base_health(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=1,
        region_key=None,
    )

    assert result["summary"]["eligible_members"] == 0
    assert result["summary"]["utilization_pct"] == 0.0
    assert result["source"]["available"] is False


def test_member_detail_splits_with_and_without_visit(
    monkeypatch,
):
    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            _state(),
            (1, 2),
        ),
    )

    with_visit = (
        health.attendance_base_health_members(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status="WITH_VISIT",
            page=1,
            page_size=50,
        )
    )
    without_visit = (
        health.attendance_base_health_members(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status="WITHOUT_VISIT",
            page=1,
            page_size=50,
        )
    )

    assert with_visit["count"] == 2
    assert {
        row["id_socio"]
        for row in with_visit["rows"]
    } == {"100", "300"}
    assert all(
        row["has_visit"] is True
        for row in with_visit["rows"]
    )

    assert without_visit["count"] == 2
    assert {
        row["id_socio"]
        for row in without_visit["rows"]
    } == {"200", "400"}
    assert all(
        row["has_visit"] is False
        for row in without_visit["rows"]
    )


def test_member_detail_rejects_unknown_status(
    monkeypatch,
):
    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            _state(),
            (1,),
        ),
    )

    with pytest.raises(
        SportsAnalysisValidationError
    ):
        health.attendance_base_health_members(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status="ALL",
        )


def test_record_member_visits_accumulates_count_and_dates():
    stats: dict[str, health._MemberVisitStats] = {}

    health._record_member_visits(
        stats,
        id_socio="100",
        visit_count=2,
        business_date=date(2026, 9, 10),
    )
    health._record_member_visits(
        stats,
        id_socio="100",
        visit_count=3,
        business_date=date(2026, 9, 5),
    )
    health._record_member_visits(
        stats,
        id_socio="100",
        visit_count=1,
        business_date=date(2026, 9, 20),
    )

    assert stats["100"] == health._MemberVisitStats(
        visit_count=6,
        first_visit_date=date(2026, 9, 5),
        last_visit_date=date(2026, 9, 20),
    )


def test_frequency_uses_real_eligible_days():
    member = _member(
        "100",
        member_since=date(2026, 9, 15),
        expiration_date=date(2026, 9, 21),
    )

    days = health._member_eligible_days(
        member,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 30),
    )

    frequency = health._member_weekly_frequency(
        member,
        health._MemberVisitStats(
            visit_count=2,
            first_visit_date=date(2026, 9, 15),
            last_visit_date=date(2026, 9, 20),
        ),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 30),
    )

    assert days == 7
    assert frequency == 2.0


def test_frequency_metrics_include_zero_and_partial_members():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                member_since=date(2026, 9, 1),
                expiration_date=date(2026, 9, 7),
            ),
            "200": _member(
                "200",
                member_since=date(2026, 9, 1),
                expiration_date=date(2026, 9, 14),
            ),
            "300": _member(
                "300",
                member_since=date(2026, 9, 1),
                expiration_date=date(2026, 9, 7),
            ),
        },
        visited_member_ids=frozenset({"100", "200"}),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=4,
        resolved_visits=4,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=2,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 5),
            ),
            "200": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 2),
                last_visit_date=date(2026, 9, 2),
            ),
        },
    )

    metrics = health._frequency_metrics(
        state,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 30),
    )

    assert metrics["average_per_week"] == 0.83
    assert metrics["median_per_week"] == 0.5
    assert (
        metrics["less_than_one_per_week_count"]
        == 1
    )
    assert [
        row["count"]
        for row in metrics["distribution"]
    ] == [1, 1, 0, 1, 0]


def test_recency_uses_date_to_and_known_last_visit():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
            "200": _member("200"),
            "300": _member("300"),
            "400": _member("400"),
            "500": _member("500"),
        },
        visited_member_ids=frozenset(
            {"100", "200", "300", "400"}
        ),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=4,
        resolved_visits=4,
        member_visit_stats={},
        last_known_visit_by_member={
            "100": date(2026, 9, 25),
            "200": date(2026, 9, 17),
            "300": date(2026, 9, 11),
            "400": date(2026, 9, 1),
        },
    )

    result = health._recency_metrics(
        state,
        date_to=date(2026, 9, 25),
    )

    assert (
        result[
            "members_14_plus_days_without_visit"
        ]
        == 2
    )
    assert [
        row["count"]
        for row in result["distribution"]
    ] == [1, 2, 0, 1, 1]


def test_recency_exactly_14_days_counts_in_14_plus():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
        },
        visited_member_ids=frozenset(),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=0,
        resolved_visits=0,
        last_known_visit_by_member={
            "100": date(2026, 9, 11),
        },
    )

    result = health._recency_metrics(
        state,
        date_to=date(2026, 9, 25),
    )

    assert (
        result[
            "members_14_plus_days_without_visit"
        ]
        == 1
    )
    assert result["distribution"][1]["count"] == 1


def test_historical_recency_skips_when_history_is_unavailable(
    monkeypatch,
):
    called = False

    def _unexpected_query(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError(
            "No debe consultar histórico sin datos previos."
        )

    monkeypatch.setattr(
        health,
        "_has_historical_attendance_before",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        health.db.session,
        "query",
        _unexpected_query,
    )

    result = health._load_historical_last_visits(
        {
            "100": _member("100"),
        },
        {},
        date_before=date(2026, 9, 1),
    )

    assert result == {}
    assert called is False


def test_activation_classifies_new_members():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                member_since=date(2026, 9, 1),
            ),
            "200": _member(
                "200",
                member_since=date(2026, 9, 1),
            ),
            "300": _member(
                "300",
                member_since=date(2026, 9, 1),
            ),
            "400": _member(
                "400",
                member_since=date(2026, 9, 1),
            ),
            "500": _member(
                "500",
                member_since=date(2026, 9, 1),
            ),
            "600": _member(
                "600",
                member_since=date(2026, 9, 20),
            ),
            "700": _member(
                "700",
                member_since=date(2026, 8, 20),
            ),
        },
        visited_member_ids=frozenset(
            {"100", "200", "300", "400", "700"}
        ),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=5,
        resolved_visits=5,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 1),
            ),
            "200": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 3),
                last_visit_date=date(2026, 9, 3),
            ),
            "300": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 6),
                last_visit_date=date(2026, 9, 6),
            ),
            "400": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 10),
                last_visit_date=date(2026, 9, 10),
            ),
            "700": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 2),
                last_visit_date=date(2026, 9, 2),
            ),
        },
    )

    result = health._activation_metrics(
        state,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
    )

    assert result["new_members"] == 6
    assert [
        row["count"]
        for row in result["distribution"]
    ] == [1, 1, 1, 1, 1, 1]


def test_activation_exactly_seven_days_is_not_pending():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                member_since=date(2026, 9, 18),
            ),
        },
        visited_member_ids=frozenset(),
        snapshot_dates=(date(2026, 9, 18),),
        total_visits_checked=0,
        resolved_visits=0,
    )

    result = health._activation_metrics(
        state,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
    )

    assert result["distribution"][4]["count"] == 1
    assert (
        result["distribution"][4]["label"]
        == "7+ días sin primera visita"
    )
    assert result["distribution"][5]["count"] == 0
    assert (
        result["distribution"][5]["label"]
        == "Alta reciente, aún sin visita"
    )


def test_activation_detail_matches_activation_buckets(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                member_since=date(2026, 9, 1),
            ),
            "200": _member(
                "200",
                member_since=date(2026, 9, 1),
            ),
            "300": _member(
                "300",
                member_since=date(2026, 9, 1),
            ),
            "400": _member(
                "400",
                member_since=date(2026, 9, 1),
            ),
            "500": _member(
                "500",
                member_since=date(2026, 9, 1),
            ),
            "600": _member(
                "600",
                member_since=date(2026, 9, 20),
            ),
            "700": _member(
                "700",
                member_since=date(2026, 8, 20),
            ),
        },
        visited_member_ids=frozenset(
            {"100", "200", "300", "400", "700"}
        ),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=5,
        resolved_visits=5,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 1),
            ),
            "200": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 3),
                last_visit_date=date(2026, 9, 3),
            ),
            "300": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 6),
                last_visit_date=date(2026, 9, 6),
            ),
            "400": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 10),
                last_visit_date=date(2026, 9, 10),
            ),
            "700": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 2),
                last_visit_date=date(2026, 9, 2),
            ),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    expected = {
        "ACTIVATION_SAME_DAY": "100",
        "ACTIVATION_1_3": "200",
        "ACTIVATION_4_7": "300",
        "ACTIVATION_8_PLUS": "400",
        "ACTIVATION_NO_FIRST_VISIT": "500",
        "ACTIVATION_RECENT_NO_VISIT": "600",
    }

    for status, id_socio in expected.items():
        result = health.attendance_base_health_members(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status=status,
        )

        assert result["count"] == 1
        assert [
            row["id_socio"]
            for row in result["rows"]
        ] == [id_socio]


def test_follow_up_uses_recency_or_low_frequency_once():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                expiration_date=date(2026, 12, 31),
            ),
            "200": _member(
                "200",
                expiration_date=date(2026, 12, 31),
            ),
            "300": _member(
                "300",
                expiration_date=date(2026, 12, 31),
            ),
            "400": _member(
                "400",
                expiration_date=date(2026, 9, 20),
            ),
        },
        visited_member_ids=frozenset(
            {"100", "200", "300"}
        ),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=6,
        resolved_visits=6,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=4,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 5),
            ),
            "200": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 20),
                last_visit_date=date(2026, 9, 20),
            ),
            "300": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 1),
            ),
        },
        last_known_visit_by_member={
            "100": date(2026, 9, 5),
            "200": date(2026, 9, 20),
            "300": date(2026, 9, 1),
        },
    )

    result = health._follow_up_metrics(
        state,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
    )

    assert result["count"] == 3
    assert result["member_ids"] == frozenset(
        {"100", "200", "300"}
    )
    assert result["by_recency"] == 2
    assert result["by_low_frequency"] == 2


def test_follow_up_excludes_member_not_active_at_date_to():
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                expiration_date=date(2026, 9, 20),
            ),
        },
        visited_member_ids=frozenset(),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=0,
        resolved_visits=0,
    )

    result = health._follow_up_metrics(
        state,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
    )

    assert result["count"] == 0
    assert result["member_ids"] == frozenset()


def test_member_detail_supports_follow_up_with_behavior_fields(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
            "200": _member("200"),
        },
        visited_member_ids=frozenset({"100", "200"}),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=3,
        resolved_visits=3,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 1),
            ),
            "200": health._MemberVisitStats(
                visit_count=2,
                first_visit_date=date(2026, 9, 20),
                last_visit_date=date(2026, 9, 25),
            ),
        },
        last_known_visit_by_member={
            "100": date(2026, 9, 1),
            "200": date(2026, 9, 25),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    result = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="FOLLOW_UP",
    )

    assert result["count"] == 2
    row = next(
        item
        for item in result["rows"]
        if item["id_socio"] == "100"
    )
    assert row["visit_count"] == 1
    assert row["last_visit_date"] == "2026-09-01"
    assert row["days_since_last_visit"] == 24
    assert row["frequency_per_week"] == 0.28


def test_member_detail_supports_recency_and_frequency_buckets(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
            "200": _member("200"),
            "300": _member("300"),
        },
        visited_member_ids=frozenset({"100", "200"}),
        snapshot_dates=(date(2026, 9, 1),),
        total_visits_checked=4,
        resolved_visits=4,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 11),
                last_visit_date=date(2026, 9, 11),
            ),
            "200": health._MemberVisitStats(
                visit_count=11,
                first_visit_date=date(2026, 9, 1),
                last_visit_date=date(2026, 9, 25),
            ),
        },
        last_known_visit_by_member={
            "100": date(2026, 9, 11),
            "200": date(2026, 9, 25),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    recency = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="RECENCY_8_14",
    )
    frequency = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="FREQUENCY_GTE_3",
    )
    no_recorded = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="RECENCY_NO_RECORDED",
    )

    assert [
        row["id_socio"]
        for row in recency["rows"]
    ] == ["100"]
    assert [
        row["id_socio"]
        for row in frequency["rows"]
    ] == ["200"]
    assert [
        row["id_socio"]
        for row in no_recorded["rows"]
    ] == ["300"]



def test_base_health_keeps_non_kpi_members_separate(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
            "200": _member("200"),
        },
        visited_member_ids=frozenset(
            {"100", "900"}
        ),
        snapshot_dates=(date(2026, 9, 25),),
        total_visits_checked=2,
        resolved_visits=2,
        other_active_members={
            "900": _member(
                "900",
                applies_kpi=False,
                tariff="SEMANA $299",
            ),
            "901": _member(
                "901",
                applies_kpi=False,
                tariff="BECA 6 MESES",
            ),
            "902": _member(
                "902",
                applies_kpi=False,
                tariff="SEMANA $299",
            ),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    result = health.attendance_base_health(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
    )

    assert result["summary"]["eligible_members"] == 2
    assert result["summary"]["members_with_visit"] == 1
    assert (
        result["other_active_accesses"]["count"]
        == 3
    )
    assert (
        result["other_active_accesses"][
            "tariff_distribution"
        ]
        == [
            {
                "tariff": "SEMANA $299",
                "count": 2,
            },
            {
                "tariff": "BECA 6 MESES",
                "count": 1,
            },
        ]
    )



def test_other_active_access_detail_uses_non_kpi_universe(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
        },
        visited_member_ids=frozenset(),
        snapshot_dates=(date(2026, 9, 25),),
        total_visits_checked=0,
        resolved_visits=0,
        other_active_members={
            "900": _member(
                "900",
                applies_kpi=False,
                tariff="PASE GYMPASS",
            ),
            "901": _member(
                "901",
                applies_kpi=False,
                tariff="SEMANA $299",
            ),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    result = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="OTHER_ACTIVE_ACCESS",
        page=1,
        page_size=50,
    )

    assert result["count"] == 2
    assert result["title"] == (
        "Otros accesos activos en el periodo"
    )
    assert {
        row["id_socio"]
        for row in result["rows"]
    } == {"900", "901"}
    assert {
        row["tariff"]
        for row in result["rows"]
    } == {"PASE GYMPASS", "SEMANA $299"}

    filtered = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="OTHER_ACTIVE_ACCESS",
        tariff="PASE GYMPASS",
        page=1,
        page_size=50,
    )

    assert filtered["count"] == 1
    assert filtered["title"] == (
        "Otros accesos activos en el periodo: "
        "PASE GYMPASS"
    )
    assert [
        row["id_socio"]
        for row in filtered["rows"]
    ] == ["900"]



def test_base_health_export_includes_phone_without_exposing_it_in_json(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member(
                "100",
                phone="6861111111",
            ),
            "200": _member(
                "200",
                phone="6862222222",
            ),
        },
        visited_member_ids=frozenset(
            {"100", "200"}
        ),
        snapshot_dates=(date(2026, 9, 25),),
        total_visits_checked=2,
        resolved_visits=2,
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    detail = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="WITH_VISIT",
        page=1,
        page_size=1,
    )

    assert detail["count"] == 2
    assert len(detail["rows"]) == 1
    assert "phone" not in detail["rows"][0]

    output, filename = (
        health.attendance_base_health_members_export(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status="WITH_VISIT",
        )
    )

    workbook = load_workbook(output)
    worksheet = workbook.active
    rows = list(
        worksheet.iter_rows(values_only=True)
    )

    assert filename == (
        "salud_base_with_visit_"
        "2026-09-01_2026-09-25.xlsx"
    )
    assert rows[0] == (
        "Socio",
        "ID socio",
        "PIN",
        "Teléfono",
        "Sucursal",
        "Alta",
        "Visitas",
        "Última visita",
        "Días sin venir",
        "Frecuencia/semana",
    )
    assert len(rows) == 3
    assert {
        row[3]
        for row in rows[1:]
    } == {
        "6861111111",
        "6862222222",
    }


def test_monthly_visit_groups_match_summary_detail_and_excel(monkeypatch):
    month_start = date(2026, 9, 1)
    cutoff = date(2026, 9, 25)
    selected_start = date(2026, 8, 15)
    visits = (0, 1, 2, 3, 4, 9, 10, 11)
    members = {
        str(count): _member(str(count), phone=f"68655501{count:02d}")
        for count in visits
    }
    members["expired"] = _member("expired", expiration_date=date(2026, 9, 24))
    state = replace(
        _state(),
        eligible_members=members,
        visited_member_ids=frozenset(str(count) for count in visits if count),
        member_visit_stats={
            str(count): health._MemberVisitStats(count, month_start, cutoff)
            for count in visits if count
        },
        other_active_members={"other": _member("other", applies_kpi=False)},
    )
    requested_starts = []

    def build_state(_scope, *, date_from, date_to, branch_id, region_key, **kwargs):
        assert (date_to, branch_id, region_key) == (cutoff, 1, "region-uno")
        requested_starts.append(date_from)
        if date_from != month_start:
            return _state(), (1,)
        return state, (1,)

    monkeypatch.setattr(health, "_build_state", build_state)
    filters = {
        "date_from": selected_start,
        "date_to": cutoff,
        "branch_id": 1,
        "region_key": "region-uno",
    }
    result = health.attendance_base_health(_scope(), **filters)
    monthly = result["monthly_visits"]

    assert requested_starts == [selected_start, month_start, date(2026, 8, 27)]
    assert monthly["date_from"] == "2026-09-01"
    assert monthly["date_to"] == "2026-09-25"
    groups = {
        "MONTHLY_VISITS_0": {0},
        "MONTHLY_VISITS_1_3": {1, 2, 3},
        "MONTHLY_VISITS_4_9": {4, 9},
        "MONTHLY_VISITS_10_PLUS": {10, 11},
    }
    assert [bucket["key"] for bucket in monthly["distribution"]] == list(groups)
    for bucket in monthly["distribution"]:
        status = bucket["key"]
        expected = groups[status]
        detail = health.attendance_base_health_members(_scope(), status=status, **filters)
        assert detail["count"] == bucket["count"] == len(expected)
        assert bucket["pct"] == round(len(expected) * 100 / len(visits), 1)
        assert {row["visit_count"] for row in detail["rows"]} == expected

        output, filename = health.attendance_base_health_members_export(
            _scope(), status=status, **filters,
        )
        with output:
            workbook = load_workbook(output)
            header, *rows = workbook.active.values
            workbook.close()
        assert filename.endswith("2026-09-01_2026-09-25.xlsx")
        assert {row[header.index("Visitas")] for row in rows} == expected
        assert {row[header.index("Teléfono")] for row in rows} == {
            f"68655501{count:02d}" for count in expected
        }

    assert requested_starts == [selected_start, month_start, date(2026, 8, 27)] + [month_start] * 8
    for status, expected in {"MONTHLY_VISITS_0_2": {0, 1, 2},
                             "MONTHLY_VISITS_3_9": {3, 4, 9}}.items():
        detail = health.attendance_base_health_members(_scope(), status=status, **filters)
        assert {row["visit_count"] for row in detail["rows"]} == expected


def test_other_active_access_export_includes_tariff_and_phone(
    monkeypatch,
):
    state = health._BaseHealthState(
        eligible_members={
            "100": _member("100"),
        },
        visited_member_ids=frozenset(),
        snapshot_dates=(date(2026, 9, 25),),
        total_visits_checked=0,
        resolved_visits=0,
        other_active_members={
            "900": _member(
                "900",
                applies_kpi=False,
                tariff="PASE GYMPASS",
                phone="6869000000",
            ),
            "901": _member(
                "901",
                applies_kpi=False,
                tariff="SEMANA $299",
                phone="6869010000",
            ),
        },
    )

    monkeypatch.setattr(
        health,
        "_build_state",
        lambda *_args, **_kwargs: (
            state,
            (1,),
        ),
    )

    output, _ = (
        health.attendance_base_health_members_export(
            _scope(),
            date_from=date(2026, 9, 1),
            date_to=date(2026, 9, 25),
            branch_id=None,
            region_key=None,
            status="OTHER_ACTIVE_ACCESS",
            tariff="PASE GYMPASS",
        )
    )

    workbook = load_workbook(output)
    worksheet = workbook.active
    rows = list(
        worksheet.iter_rows(values_only=True)
    )

    assert rows[0] == (
        "Socio",
        "ID socio",
        "PIN",
        "Teléfono",
        "Sucursal",
        "Alta",
        "Tarifa",
    )
    assert len(rows) == 2
    assert rows[1][3] == "6869000000"
    assert rows[1][6] == "PASE GYMPASS"



def test_base_health_detail_records_server_timing_stages(
    monkeypatch,
):
    member = _member("100")
    state = health._BaseHealthState(
        eligible_members={"100": member},
        visited_member_ids=frozenset({"100"}),
        snapshot_dates=(date(2026, 9, 25),),
        total_visits_checked=1,
        resolved_visits=1,
        member_visit_stats={
            "100": health._MemberVisitStats(
                visit_count=1,
                first_visit_date=date(2026, 9, 10),
                last_visit_date=date(2026, 9, 10),
            ),
        },
        last_known_visit_by_member={
            "100": date(2026, 9, 10),
        },
    )

    monkeypatch.setattr(
        health,
        "scoped_branch_catalog",
        lambda _scope: (),
    )
    monkeypatch.setattr(
        health,
        "_effective_branch_ids",
        lambda *_args, **_kwargs: (1,),
    )
    monkeypatch.setattr(
        health,
        "_load_eligible_members",
        lambda *_args, **_kwargs: (
            {"100": member},
            {},
            (date(2026, 9, 25),),
        ),
    )
    monkeypatch.setattr(
        health,
        "_load_member_visit_stats",
        lambda *_args, **_kwargs: (
            state.member_visit_stats,
            1,
            1,
        ),
    )
    monkeypatch.setattr(
        health,
        "_load_historical_last_visits",
        lambda *_args, **_kwargs: {},
    )

    timings: dict[str, float] = {}
    result = health.attendance_base_health_members(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        status="WITH_VISIT",
        page=1,
        page_size=50,
        timings=timings,
    )

    assert result["count"] == 1
    assert set(timings) == {
        "scope",
        "socios_activos",
        "visitas_periodo",
        "visitas_consulta",
        "visitas_identidad",
        "visitas_fallback",
        "historico",
        "historico_identidad",
        "historico_visitas",
        "cohorte",
        "serializacion",
        "total",
    }
    assert all(
        value >= 0
        for value in timings.values()
    )



def test_base_health_dashboard_records_server_timing(
    monkeypatch,
):
    state = _state()

    def fake_build_state(*_args, **kwargs):
        timings = kwargs.get("timings")
        if timings is not None:
            timings.update(
                {
                    "scope": 1.0,
                    "socios_activos": 2.0,
                    "visitas_periodo": 3.0,
                    "visitas_consulta": 1.0,
                    "visitas_identidad": 1.0,
                    "visitas_fallback": 1.0,
                    "historico": 4.0,
                    "historico_identidad": 1.0,
                    "historico_visitas": 3.0,
                }
            )
        return state, (1, 2)

    monkeypatch.setattr(
        health,
        "_build_state",
        fake_build_state,
    )

    timings: dict[str, float] = {}
    result = health.attendance_base_health(
        _scope(),
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 25),
        branch_id=None,
        region_key=None,
        timings=timings,
    )

    assert result["summary"]["eligible_members"] == 4
    assert "metricas" in timings
    assert "total" in timings
    assert timings["metricas"] >= 0
    assert timings["total"] >= timings["metricas"]



def test_historical_last_visit_query_uses_distinct_on_latest(
    monkeypatch,
):
    class FakeQuery:
        def __init__(self):
            self.join_target = None
            self.filter_args = ()
            self.distinct_args = ()
            self.order_args = ()

        def join(
            self,
            target,
            *_args,
            **_kwargs,
        ):
            self.join_target = target
            return self

        def filter(self, *args):
            self.filter_args = args
            return self

        def distinct(self, *args):
            self.distinct_args = args
            return self

        def order_by(self, *args):
            self.order_args = args
            return self

        def all(self):
            return [
                (
                    "00123",
                    date(2025, 1, 1),
                    date(2026, 8, 31),
                ),
            ]

    query = FakeQuery()
    monkeypatch.setattr(
        health.db.session,
        "query",
        lambda *_args: query,
    )

    rows = health._load_historical_last_visit_rows(
        [
            (
                "00123",
                date(2025, 1, 1),
            ),
        ],
        date_before=date(2026, 9, 1),
    )

    assert rows[0][2] == date(2026, 8, 31)
    assert (
        getattr(
            query.join_target,
            "name",
            None,
        )
        == "requested_keys"
    )
    assert len(query.filter_args) == 2
    assert len(query.distinct_args) == 2
    assert "member_pin" in str(
        query.distinct_args[0]
    )
    assert "member_since" in str(
        query.distinct_args[1]
    )
    assert len(query.order_args) == 3
    assert "business_date DESC" in str(
        query.order_args[2]
    )



def test_historical_visit_batches_record_individual_timings(
    monkeypatch,
):
    identity_batches = []

    def fake_identity_rows(keys):
        identity_batches.append(keys)
        return [
            (pin, member_since, 1, pin.removeprefix("PIN-"))
            for pin, member_since in keys
        ]

    monkeypatch.setattr(
        health,
        "_has_historical_attendance_before",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        health,
        "IDENTITY_BATCH_SIZE",
        1,
    )
    monkeypatch.setattr(
        health,
        "_load_historical_identity_rows",
        fake_identity_rows,
    )

    def fake_last_visit_rows(
        keys,
        *,
        date_before,
    ):
        del date_before
        pin, member_since = keys[0]
        visit_date = (
            date(2026, 8, 20)
            if pin == "PIN-100"
            else date(2026, 8, 22)
        )
        return [
            (
                pin,
                member_since,
                visit_date,
            ),
        ]

    monkeypatch.setattr(
        health,
        "_load_historical_last_visit_rows",
        fake_last_visit_rows,
    )

    timings: dict[str, float] = {}
    result = health._load_historical_last_visits(
        {
            "100": _member("100"),
            "200": _member("200"),
        },
        {},
        date_before=date(2026, 9, 1),
        timings=timings,
    )

    assert result == {
        "100": date(2026, 8, 20),
        "200": date(2026, 8, 22),
    }
    assert "hist_q1" in timings
    assert "hist_q2" in timings
    assert "hist_q3" not in timings
    assert timings["hist_q1"] >= 0
    assert timings["hist_q2"] >= 0
    assert len(identity_batches) == 2
    assert all(len(batch) == 1 for batch in identity_batches)


def test_historical_identity_query_correlates_all_canonical_candidates(
    monkeypatch,
):
    statements = []
    expected = [("00123", date(2025, 1, 1), 2, "100")]

    def execute(statement):
        statements.append(statement)
        return SimpleNamespace(all=lambda: expected)

    monkeypatch.setattr(health.db.session, "execute", execute)
    rows = health._load_historical_identity_rows(
        [("00123", date(2025, 1, 1))]
    )

    assert rows == expected
    compiled = statements[0].compile(dialect=postgresql.dialect())
    sql = str(compiled)
    assert "JOIN LATERAL" in sql
    assert sql.count("VALUES") == 1
    assert "socios_activos_snapshot_rows.pin = requested_identities.pin" in sql
    assert (
        "date(socios_activos_snapshot_rows.fecha_ingreso_local) "
        "= requested_identities.member_since"
    ) in sql
    assert "count(distinct(socios_activos_snapshot_rows.id_socio))" in sql
    assert "min(socios_activos_snapshot_rows.id_socio)" in sql
    assert "socios_activos_snapshots.is_canonical IS true" in sql
    assert "socios_activos_snapshots.id = socios_activos_snapshot_rows.snapshot_id" in sql
    assert "socios_activos_snapshots.report_type_key =" in sql
    assert "socios_activos_snapshots.snapshot_kind =" in sql
    assert "GROUP BY socios_activos_snapshot_rows.pin, date(" in sql
    assert "LIMIT" not in sql
    assert "cutoff_date" not in sql
    assert {"socios_activos", "daily", "00123", date(2025, 1, 1)} <= set(
        compiled.params.values()
    )


@pytest.mark.parametrize(
    ("candidate_count", "id_socio", "accepted"),
    [(1, "100", True), (2, "100", False), (0, None, False), (1, " ", False)],
)
def test_historical_identity_keeps_ambiguity_and_empty_id_rules(
    monkeypatch, candidate_count, id_socio, accepted,
):
    member = _member("100")
    key = (member.pin, member.member_since)
    visit_calls = []
    monkeypatch.setattr(health, "_has_historical_attendance_before", lambda *_: True)
    monkeypatch.setattr(
        health, "_load_historical_identity_rows",
        lambda keys: [(key[0], key[1], candidate_count, id_socio)],
    )

    def visits(keys, *, date_before):
        visit_calls.append((keys, date_before))
        return [(key[0], key[1], date(2026, 8, 31))]

    monkeypatch.setattr(health, "_load_historical_last_visit_rows", visits)
    result = health._load_historical_last_visits(
        {"100": member}, {}, date_before=date(2026, 9, 1),
    )
    assert result == ({"100": date(2026, 8, 31)} if accepted else {})
    assert visit_calls == ([([key], date(2026, 9, 1))] if accepted else [])


def test_historical_identity_deduplicates_keys_and_preserves_signup_date(
    monkeypatch,
):
    first = replace(_member("100"), pin="00123")
    second = replace(_member("200"), pin="00123", member_since=date(2025, 1, 1))
    duplicate = replace(first, id_socio="300")
    visited = _member("400")
    missing_date = _member("500", member_since=None)
    identity_calls = []
    monkeypatch.setattr(health, "_has_historical_attendance_before", lambda *_: True)

    def identities(keys):
        identity_calls.append(set(keys))
        return [
            (first.pin, first.member_since, 1, "100"),
            (second.pin, second.member_since, 1, "200"),
        ]

    def visits(keys, *, date_before):
        assert date_before == date(2026, 9, 1)
        assert set(keys) == identity_calls[0]
        return [
            (first.pin, first.member_since, date(2026, 8, 31)),
            (second.pin, second.member_since, date(2026, 7, 1)),
        ]

    monkeypatch.setattr(health, "_load_historical_identity_rows", identities)
    monkeypatch.setattr(health, "_load_historical_last_visit_rows", visits)
    result = health._load_historical_last_visits(
        {m.id_socio: m for m in (first, second, duplicate, visited, missing_date)},
        {"400": health._MemberVisitStats(1, date(2026, 9, 2), date(2026, 9, 2))},
        date_before=date(2026, 9, 1),
    )
    assert identity_calls == [{(first.pin, first.member_since), (second.pin, second.member_since)}]
    assert result == {"100": date(2026, 8, 31), "200": date(2026, 7, 1)}


def test_retention_risk_rolling_window_summary_detail_and_export(monkeypatch):
    cutoff = date(2026, 11, 15)
    start = date(2026, 10, 17)
    counts = {"1": 1, "2": 3, "3": 2, "4": 2, "5": 0, "6": 4, "7": 1, "8": 1}
    members = {key: _member(key) for key in counts}
    members["1"] = _member("1", member_since=date(2026, 10, 16))
    members["4"] = _member("4", member_since=date(2026, 10, 25))
    members["7"] = _member("7", expiration_date=date(2026, 11, 14))
    members["8"] = _member("8", member_since=None)
    last = {"1": date(2026, 11, 1), "2": date(2026, 10, 20),
            "3": date(2026, 11, 2), "4": date(2026, 10, 30)}
    state = replace(
        _state(), eligible_members=members, snapshot_dates=(cutoff,),
        visited_member_ids=frozenset(k for k, n in counts.items() if n),
        member_visit_stats={
            k: health._MemberVisitStats(n, last.get(k, date(2026, 11, 1)),
                                        last.get(k, date(2026, 11, 1)))
            for k, n in counts.items() if n
        },
    )
    seen = []

    def build_state(_scope, *, date_from, date_to, **kwargs):
        seen.append(date_from)
        assert date_to == cutoff
        return state, (1,)

    monkeypatch.setattr(health, "_build_state", build_state)
    filters = dict(date_from=cutoff.replace(day=1), date_to=cutoff, branch_id=1, region_key=None)
    risk = health.attendance_base_health(_scope(), **filters)["retention_risk"]
    assert risk["date_from"] == start.isoformat()
    assert risk["date_to"] == cutoff.isoformat()
    expected = {"RETENTION_CANDIDATE": {"1", "2"}, "RETENTION_OBSERVATION": {"3", "4", "8"}}
    for bucket in risk["distribution"]:
        status = bucket["key"]
        detail = health.attendance_base_health_members(_scope(), status=status, **filters)
        assert detail["count"] == bucket["count"] == len(expected[status])
        assert {row["id_socio"] for row in detail["rows"]} == expected[status]
        output, filename = health.attendance_base_health_members_export(_scope(), status=status, **filters)
        with output:
            workbook = load_workbook(output)
            header, *rows = workbook.active.values
            workbook.close()
        assert filename.endswith("2026-10-17_2026-11-15.xlsx")
        assert len(rows) == len(expected[status])
    assert seen == [cutoff.replace(day=1), start] + [start] * 4


def test_retention_cohort_preserves_population_and_counts_only_post_detection_visits(monkeypatch):
    cutoff = date(2026, 11, 15)
    evaluation = date(2026, 11, 30)
    initial_last = date(2026, 10, 30)
    members = {k: _member(k, phone="6865550100") for k in ("zero", "low", "high", "gone", "expired", "excluded")}
    initial_stats = {
        k: health._MemberVisitStats(4 if k == "excluded" else 2, initial_last, initial_last)
        for k in members
    }
    baseline = replace(_state(), eligible_members=members, snapshot_dates=(cutoff,),
                       member_visit_stats=initial_stats, visited_member_ids=frozenset(initial_stats))
    end_members = {k: members[k] for k in ("zero", "low", "high", "expired", "excluded")}
    end_members["expired"] = replace(members["expired"], expiration_date=date(2026, 11, 29))
    last = date(2026, 11, 21)
    stats = {"low": health._MemberVisitStats(1, last, last),
             "high": health._MemberVisitStats(4, last, last),
             "gone": health._MemberVisitStats(2, last, last),
             "excluded": health._MemberVisitStats(10, last, last)}
    def load_baseline(scope, **kwargs):
        assert kwargs == dict(date_from=date(2026, 10, 17), date_to=cutoff,
                              branch_id=1, region_key="region-uno", include_historical_visits=False)
        return baseline, (1,)
    def load_end(branch_ids, **kwargs):
        assert branch_ids == (1,)
        assert kwargs == dict(date_from=date(2026, 11, 1), date_to=evaluation)
        return end_members, {}, (evaluation,)
    def load_visits(branch_ids, **kwargs):
        assert branch_ids == (1, 2, 3)
        assert kwargs == dict(date_from=date(2026, 11, 16), date_to=evaluation)
        return stats, 100, 90
    monkeypatch.setattr(health, "_build_state", load_baseline)
    monkeypatch.setattr(health, "_load_eligible_members", load_end)
    monkeypatch.setattr(health, "_load_member_visit_stats", load_visits)
    filters = dict(date_from=cutoff, date_to=evaluation, branch_id=1, region_key="region-uno")
    summary = health.attendance_retention_cohort(_scope(), **filters)
    expected = {"COHORT_NO_RETURN": {"zero"}, "COHORT_RETURN_LOW": {"low"},
                "COHORT_RETURN_4_PLUS": {"high"}, "COHORT_OUTSIDE_BASE": {"gone", "expired"}}
    assert summary["total"] == 5
    assert summary["detection_snapshot_date"] == "2026-11-15"
    assert summary["evaluation_snapshot_date"] == "2026-11-30"
    assert summary["visits_checked"] == 100
    assert summary["visits_resolved"] == 90
    for bucket in summary["distribution"]:
        status = bucket["key"]
        detail = health.attendance_base_health_members(_scope(), status=status, **filters)
        assert detail["count"] == bucket["count"] == len(expected[status])
        assert {row["id_socio"] for row in detail["rows"]} == expected[status]
        for row in detail["rows"]:
            key = row["id_socio"]
            assert row["cohort_initial_visits"] == 2
            assert row["cohort_initial_last_visit"] == "2026-10-30"
            assert row["visit_count"] == (stats[key].visit_count if key in stats else 0)
            assert row["last_visit_date"] == ("2026-11-21" if key in stats else "2026-10-30")
        output, filename = health.attendance_base_health_members_export(_scope(), status=status, **filters)
        with output:
            workbook = load_workbook(output)
            header, *rows = workbook.active.values
            workbook.close()
        assert filename.endswith("2026-11-15_2026-11-30.xlsx")
        assert {row[header.index("ID socio")] for row in rows} == expected[status]
        assert {row[header.index("Visitas al detectar (30 d\u00edas)")] for row in rows} == {2}
        assert {row[header.index("Visitas posteriores")] for row in rows} == {
            stats[k].visit_count if k in stats else 0 for k in expected[status]
        }


@pytest.mark.parametrize("evaluation", [date(2026, 11, 14), date(2026, 11, 15), date(2026, 12, 16)])
def test_retention_cohort_rejects_invalid_follow_up_range(evaluation):
    with pytest.raises(SportsAnalysisValidationError, match="1 y 30"):
        health.attendance_retention_cohort(
            _scope(), date_from=date(2026, 11, 15), date_to=evaluation,
            branch_id=None, region_key=None,
        )


def test_retention_cohort_does_not_classify_no_source_as_absence(monkeypatch):
    cutoff = date(2026, 11, 15)
    evaluation = date(2026, 11, 30)
    initial = date(2026, 10, 30)
    baseline = replace(_state(), snapshot_dates=(cutoff,), eligible_members={"100": _member("100")},
                       member_visit_stats={"100": health._MemberVisitStats(1, initial, initial)})
    monkeypatch.setattr(health, "_build_state", lambda *a, **k: (baseline, (1,)))
    monkeypatch.setattr(health, "_load_eligible_members", lambda *a, **k: ({}, {}, ()))
    filters = dict(date_from=cutoff, date_to=evaluation, branch_id=1, region_key=None)
    with pytest.raises(SportsAnalysisValidationError, match="snapshots"):
        health.attendance_retention_cohort(_scope(), **filters)
    monkeypatch.setattr(health, "_load_eligible_members", lambda *a, **k: (baseline.eligible_members, {}, (evaluation,)))
    monkeypatch.setattr(health, "_load_member_visit_stats", lambda *a, **k: ({}, 0, 0))
    with pytest.raises(SportsAnalysisValidationError, match="asistencia"):
        health.attendance_retention_cohort(_scope(), **filters)


def test_retention_only_matches_legacy_summary_without_historical_load(monkeypatch):
    from datetime import timedelta
    cutoff = date(2026, 11, 15)
    start = date(2026, 10, 17)
    last = cutoff - timedelta(days=15)
    state = replace(
        _state(), snapshot_dates=(cutoff,), eligible_members={"100": _member("100")},
        visited_member_ids=frozenset({"100"}),
        member_visit_stats={"100": health._MemberVisitStats(2, last, last)},
    )
    calls = []
    def fake_build(scope, **kwargs):
        calls.append(kwargs)
        return state, (1,)
    monkeypatch.setattr(health, "_build_state", fake_build)
    filters = dict(date_from=cutoff.replace(day=1), date_to=cutoff, branch_id=1, region_key="region-uno")
    old = health.attendance_base_health(_scope(), **filters)
    assert len(calls) == 2
    calls.clear()
    new = health.attendance_base_health(_scope(), include_retention=False, **filters)
    assert len(calls) == 1
    assert new == {**old, "retention_risk": None}
    calls.clear()
    risk = health.attendance_retention_risk(_scope(), **filters)
    assert calls == [dict(date_from=start, date_to=cutoff, branch_id=1, region_key="region-uno",
                          include_historical_visits=False)]
    assert risk == old["retention_risk"]
    assert risk["distribution"][0]["count"] == 1


def test_retention_only_missing_source_returns_none(monkeypatch):
    monkeypatch.setattr(health, "_build_state",
                        lambda *a, **kw: (replace(_state(), snapshot_dates=()), (1,)))
    assert health.attendance_retention_risk(
        _scope(), date_from=date(2026, 11, 30), date_to=date(2026, 11, 30),
        branch_id=1, region_key=None,
    ) is None
