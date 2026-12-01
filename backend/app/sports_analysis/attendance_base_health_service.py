from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from math import ceil
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Date, String, column, func, or_, select, true, values

from app.extensions import db
from app.models.attendance import WarehouseAttendanceVisitORM
from app.models.warehouse import (
    SociosActivosSnapshotORM,
    SociosActivosSnapshotRowORM,
    TrackBranchAliasORM,
    TrackBranchCatalogORM,
)
from app.routine_control.pipeline.branch_resolver import (
    GASCA_SOURCE_FAMILY,
)

from .attendance_access import (
    SportsAnalysisScope,
    scoped_branch_catalog,
)
from .attendance_export_service import (
    build_attendance_workbook,
)
from .attendance_identity_service import (
    resolve_attendance_identities,
)
from .attendance_query_service import (
    SportsAnalysisValidationError,
    _effective_branch_ids,
    _validate_date_range,
)


BASE_HEALTH_STATUS_WITH_VISIT = "WITH_VISIT"
BASE_HEALTH_STATUS_WITHOUT_VISIT = "WITHOUT_VISIT"
BASE_HEALTH_STATUS_FOLLOW_UP = "FOLLOW_UP"
BASE_HEALTH_STATUS_RECENCY_14_PLUS = "RECENCY_14_PLUS"
BASE_HEALTH_STATUS_RECENCY_0_7 = "RECENCY_0_7"
BASE_HEALTH_STATUS_RECENCY_8_14 = "RECENCY_8_14"
BASE_HEALTH_STATUS_RECENCY_15_21 = "RECENCY_15_21"
BASE_HEALTH_STATUS_RECENCY_22_PLUS = "RECENCY_22_PLUS"
BASE_HEALTH_STATUS_RECENCY_NO_RECORDED = (
    "RECENCY_NO_RECORDED"
)
BASE_HEALTH_STATUS_FREQUENCY_ZERO = "FREQUENCY_ZERO"
BASE_HEALTH_STATUS_FREQUENCY_LT_1 = "FREQUENCY_LT_1"
BASE_HEALTH_STATUS_FREQUENCY_1_1_99 = (
    "FREQUENCY_1_1_99"
)
BASE_HEALTH_STATUS_FREQUENCY_2_2_99 = (
    "FREQUENCY_2_2_99"
)
BASE_HEALTH_STATUS_FREQUENCY_GTE_3 = "FREQUENCY_GTE_3"
BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS = (
    "OTHER_ACTIVE_ACCESS"
)
BASE_HEALTH_STATUS_ACTIVATION_SAME_DAY = (
    "ACTIVATION_SAME_DAY"
)
BASE_HEALTH_STATUS_ACTIVATION_1_3 = "ACTIVATION_1_3"
BASE_HEALTH_STATUS_ACTIVATION_4_7 = "ACTIVATION_4_7"
BASE_HEALTH_STATUS_ACTIVATION_8_PLUS = (
    "ACTIVATION_8_PLUS"
)
BASE_HEALTH_STATUS_ACTIVATION_NO_FIRST_VISIT = (
    "ACTIVATION_NO_FIRST_VISIT"
)
BASE_HEALTH_STATUS_ACTIVATION_RECENT_NO_VISIT = (
    "ACTIVATION_RECENT_NO_VISIT"
)

BASE_HEALTH_ACTIVATION_STATUSES = {
    BASE_HEALTH_STATUS_ACTIVATION_SAME_DAY,
    BASE_HEALTH_STATUS_ACTIVATION_1_3,
    BASE_HEALTH_STATUS_ACTIVATION_4_7,
    BASE_HEALTH_STATUS_ACTIVATION_8_PLUS,
    BASE_HEALTH_STATUS_ACTIVATION_NO_FIRST_VISIT,
    BASE_HEALTH_STATUS_ACTIVATION_RECENT_NO_VISIT,
}

MONTHLY_VISIT_BUCKETS = {
    "MONTHLY_VISITS_0": "0 visitas",
    "MONTHLY_VISITS_1_3": "1 a 3 visitas",
    "MONTHLY_VISITS_4_9": "4 a 9 visitas",
    "MONTHLY_VISITS_10_PLUS": "10 o más visitas",
}
# Keep previously published detail/export filters valid.
LEGACY_MONTHLY_VISIT_BUCKETS = {
    "MONTHLY_VISITS_0_2": "0 a 2 visitas",
    "MONTHLY_VISITS_3_9": "3 a 9 visitas",
}
MONTHLY_VISIT_DETAIL_BUCKETS = {**MONTHLY_VISIT_BUCKETS, **LEGACY_MONTHLY_VISIT_BUCKETS}
RETENTION_BUCKETS = {
    "RETENTION_CANDIDATE": "Candidatos a prevención",
    "RETENTION_OBSERVATION": "En observación",
}
RETENTION_COHORT_BUCKETS = {
    "COHORT_NO_RETURN": "Sin retorno registrado",
    "COHORT_RETURN_LOW": "Regresaron con 1 a 3 visitas",
    "COHORT_RETURN_4_PLUS": "Regresaron con 4 o más visitas",
    "COHORT_OUTSIDE_BASE": "Fuera de la base elegible al corte",
}
RETENTION_WINDOW_DAYS = 30
RETENTION_MIN_ABSENCE_DAYS = 14
RETENTION_MIN_MEMBERSHIP_DAYS = 30

BASE_HEALTH_MEMBER_STATUSES = {
    BASE_HEALTH_STATUS_WITH_VISIT,
    BASE_HEALTH_STATUS_WITHOUT_VISIT,
    BASE_HEALTH_STATUS_FOLLOW_UP,
    BASE_HEALTH_STATUS_RECENCY_14_PLUS,
    BASE_HEALTH_STATUS_RECENCY_0_7,
    BASE_HEALTH_STATUS_RECENCY_8_14,
    BASE_HEALTH_STATUS_RECENCY_15_21,
    BASE_HEALTH_STATUS_RECENCY_22_PLUS,
    BASE_HEALTH_STATUS_RECENCY_NO_RECORDED,
    BASE_HEALTH_STATUS_FREQUENCY_ZERO,
    BASE_HEALTH_STATUS_FREQUENCY_LT_1,
    BASE_HEALTH_STATUS_FREQUENCY_1_1_99,
    BASE_HEALTH_STATUS_FREQUENCY_2_2_99,
    BASE_HEALTH_STATUS_FREQUENCY_GTE_3,
    BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS,
    *BASE_HEALTH_ACTIVATION_STATUSES,
    *MONTHLY_VISIT_DETAIL_BUCKETS,
    *RETENTION_BUCKETS,
    *RETENTION_COHORT_BUCKETS,
}

BASE_HEALTH_MEMBER_TITLES = {
    **{
        status: f"Socios con {label} en el mes"
        for status, label in MONTHLY_VISIT_DETAIL_BUCKETS.items()
    },
    **RETENTION_BUCKETS,
    **RETENTION_COHORT_BUCKETS,
    BASE_HEALTH_STATUS_WITH_VISIT: (
        "Socios con visita"
    ),
    BASE_HEALTH_STATUS_WITHOUT_VISIT: (
        "Socios sin visita"
    ),
    BASE_HEALTH_STATUS_FOLLOW_UP: (
        "Socios para seguimiento"
    ),
    BASE_HEALTH_STATUS_RECENCY_14_PLUS: (
        "Socios con 14+ días sin venir"
    ),
    BASE_HEALTH_STATUS_RECENCY_0_7: "Última visita: 0–7 días",
    BASE_HEALTH_STATUS_RECENCY_8_14: "Última visita: 8–14 días",
    BASE_HEALTH_STATUS_RECENCY_15_21: "Última visita: 15–21 días",
    BASE_HEALTH_STATUS_RECENCY_22_PLUS: "Última visita: 22+ días",
    BASE_HEALTH_STATUS_RECENCY_NO_RECORDED: (
        "Socios sin visita registrada"
    ),
    BASE_HEALTH_STATUS_FREQUENCY_ZERO: "Socios con 0 visitas",
    BASE_HEALTH_STATUS_FREQUENCY_LT_1: (
        "Socios con menos de 1 visita por semana"
    ),
    BASE_HEALTH_STATUS_FREQUENCY_1_1_99: (
        "Socios con 1.00 a 1.99 visitas por semana"
    ),
    BASE_HEALTH_STATUS_FREQUENCY_2_2_99: (
        "Socios con 2.00 a 2.99 visitas por semana"
    ),
    BASE_HEALTH_STATUS_FREQUENCY_GTE_3: (
        "Socios con 3.00 o más visitas por semana"
    ),
    BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS: (
        "Otros accesos activos en el periodo"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_SAME_DAY: (
        "Primera visita: mismo día"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_1_3: (
        "Primera visita: 1–3 días"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_4_7: (
        "Primera visita: 4–7 días"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_8_PLUS: (
        "Primera visita: 8+ días"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_NO_FIRST_VISIT: (
        "7+ días sin primera visita"
    ),
    BASE_HEALTH_STATUS_ACTIVATION_RECENT_NO_VISIT: (
        "Alta reciente, aún sin visita"
    ),
}
DEFAULT_MEMBER_PAGE_SIZE = 50
MAX_MEMBER_PAGE_SIZE = 200
IDENTITY_BATCH_SIZE = 2000


@dataclass(frozen=True, slots=True)
class _EligibleMember:
    id_socio: str
    pin: str
    name: str | None
    branch_id: int
    branch_name: str
    member_since: date | None
    expiration_date: date
    snapshot_date: date
    applies_kpi: bool = True
    tariff: str | None = None
    phone: str | None = None


@dataclass(frozen=True, slots=True)
class _MemberVisitStats:
    visit_count: int
    first_visit_date: date
    last_visit_date: date


@dataclass(frozen=True, slots=True)
class _BaseHealthState:
    eligible_members: dict[str, _EligibleMember]
    visited_member_ids: frozenset[str]
    snapshot_dates: tuple[date, ...]
    total_visits_checked: int
    resolved_visits: int
    member_visit_stats: dict[
        str,
        _MemberVisitStats,
    ] = field(default_factory=dict)
    last_known_visit_by_member: dict[
        str,
        date,
    ] = field(default_factory=dict)
    other_active_members: dict[
        str,
        _EligibleMember,
    ] = field(default_factory=dict)


def attendance_base_health(
    scope: SportsAnalysisScope,
    *,
    date_from: date,
    date_to: date,
    branch_id: int | None,
    region_key: str | None,
    timings: dict[str, float] | None = None,
    include_retention: bool = True,
) -> dict[str, Any]:
    total_started = perf_counter()
    state, effective_branch_ids = _build_state(
        scope,
        date_from=date_from,
        date_to=date_to,
        branch_id=branch_id,
        region_key=region_key,
        timings=timings,
    )

    month_start = date_to.replace(day=1)
    monthly_state = state
    if date_from != month_start:
        monthly_started = perf_counter()
        monthly_state, _ = _build_state(
            scope,
            date_from=month_start,
            date_to=date_to,
            branch_id=branch_id,
            region_key=region_key,
            include_historical_visits=False,
        )
        _record_timing(timings, "visitas_mes", monthly_started)

    retention_start = date_to - timedelta(days=RETENTION_WINDOW_DAYS - 1)
    retention_state = state
    if include_retention and date_from != retention_start:
        if month_start == retention_start:
            retention_state = monthly_state
        else:
            retention_started = perf_counter()
            retention_state, _ = _build_state(
                scope,
                date_from=retention_start,
                date_to=date_to,
                branch_id=branch_id,
                region_key=region_key,
                include_historical_visits=False,
            )
            _record_timing(timings, "prevencion_desercion", retention_started)

    metrics_started = perf_counter()
    eligible_ids = set(state.eligible_members)
    with_visit_ids = (
        eligible_ids
        & set(state.visited_member_ids)
    )
    eligible_count = len(eligible_ids)
    with_visit_count = len(with_visit_ids)
    without_visit_count = (
        eligible_count - with_visit_count
    )
    utilization_pct = (
        round(
            with_visit_count
            * 100
            / eligible_count,
            1,
        )
        if eligible_count
        else 0.0
    )
    without_visit_pct = (
        round(
            without_visit_count
            * 100
            / eligible_count,
            1,
        )
        if eligible_count
        else 0.0
    )
    identity_coverage_pct = (
        round(
            state.resolved_visits
            * 100
            / state.total_visits_checked,
            1,
        )
        if state.total_visits_checked
        else 0.0
    )
    frequency = _frequency_metrics(
        state,
        date_from=date_from,
        date_to=date_to,
    )
    recency = _recency_metrics(
        state,
        date_to=date_to,
    )
    activation = _activation_metrics(
        state,
        date_from=date_from,
        date_to=date_to,
    )
    follow_up = _follow_up_metrics(
        state,
        date_from=date_from,
        date_to=date_to,
    )
    other_active_accesses = (
        _other_active_accesses_metrics(state)
    )
    monthly_visits = None
    if monthly_state.snapshot_dates:
        monthly_visits = {
            "date_from": month_start.isoformat(),
            "date_to": date_to.isoformat(),
            "distribution": _monthly_visit_distribution(monthly_state, date_to),
        }
    retention_risk = (
        _retention_risk_payload(retention_state, retention_start, date_to)
        if include_retention else None
    )
    _record_timing(
        timings,
        "metricas",
        metrics_started,
    )
    _record_timing(
        timings,
        "total",
        total_started,
    )

    return {
        "scope": {
            "role": scope.role,
            "is_global": scope.is_global,
            "allowed_branch_ids": list(
                scope.allowed_branch_ids
            ),
        },
        "filters": {
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "branch_id": branch_id,
            "region_key": region_key,
            "attendance_type": "SOCIO",
        },
        "summary": {
            "eligible_members": eligible_count,
            "members_with_visit": with_visit_count,
            "members_without_visit": (
                without_visit_count
            ),
            "utilization_pct": utilization_pct,
            "without_visit_pct": (
                without_visit_pct
            ),
            "frequency_avg_per_week": (
                frequency["average_per_week"]
            ),
            "frequency_median_per_week": (
                frequency["median_per_week"]
            ),
            "members_14_plus_days_without_visit": (
                recency[
                    "members_14_plus_days_without_visit"
                ]
            ),
            "follow_up_members": (
                follow_up["count"]
            ),
            "members_less_than_one_visit_per_week": (
                frequency[
                    "less_than_one_per_week_count"
                ]
            ),
        },
        "frequency_distribution": (
            frequency["distribution"]
        ),
        "monthly_visits": monthly_visits,
        "retention_risk": retention_risk,
        "recency_distribution": (
            recency["distribution"]
        ),
        "activation": activation,
        "other_active_accesses": (
            other_active_accesses
        ),
        "source": {
            "available": bool(
                state.snapshot_dates
            ),
            "snapshot_count": len(
                state.snapshot_dates
            ),
            "first_snapshot_date": (
                state.snapshot_dates[0].isoformat()
                if state.snapshot_dates
                else None
            ),
            "last_snapshot_date": (
                state.snapshot_dates[-1].isoformat()
                if state.snapshot_dates
                else None
            ),
            "identity_coverage_pct": (
                identity_coverage_pct
            ),
            "visits_checked": (
                state.total_visits_checked
            ),
            "visits_resolved": (
                state.resolved_visits
            ),
            "effective_branch_ids": list(
                effective_branch_ids
            ),
        },
    }


def attendance_base_health_members(
    scope: SportsAnalysisScope,
    *,
    date_from: date,
    date_to: date,
    branch_id: int | None,
    region_key: str | None,
    status: str,
    tariff: str | None = None,
    page: object = 1,
    page_size: object = DEFAULT_MEMBER_PAGE_SIZE,
    timings: dict[str, float] | None = None,
) -> dict[str, Any]:
    total_started = perf_counter()
    normalized_status = str(
        status or ""
    ).strip().upper()
    if normalized_status not in (
        BASE_HEALTH_MEMBER_STATUSES
    ):
        raise SportsAnalysisValidationError(
            "status de Salud de la base inválido."
        )

    normalized_tariff = _clean_text(tariff)
    if (
        normalized_tariff
        and normalized_status
        != BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS
    ):
        raise SportsAnalysisValidationError(
            "tariff sólo aplica a otros accesos activos."
        )

    safe_page = _positive_int(
        page,
        field_name="page",
        default=1,
    )
    safe_page_size = min(
        _positive_int(
            page_size,
            field_name="page_size",
            default=DEFAULT_MEMBER_PAGE_SIZE,
        ),
        MAX_MEMBER_PAGE_SIZE,
    )

    cohort = None
    period_start = date_from
    if normalized_status in RETENTION_COHORT_BUCKETS:
        cohort = _build_retention_cohort(
            scope, date_from=date_from, date_to=date_to,
            branch_id=branch_id, region_key=region_key,
        )
        state = cohort.state
        members = cohort.groups[normalized_status]
        period_start = date_from + timedelta(days=1)
    else:
        if normalized_status in MONTHLY_VISIT_DETAIL_BUCKETS:
            _validate_date_range(date_from, date_to)
            date_from = date_to.replace(day=1)
        elif normalized_status in RETENTION_BUCKETS:
            _validate_date_range(date_from, date_to)
            date_from = date_to - timedelta(days=RETENTION_WINDOW_DAYS - 1)
        period_start = date_from
        state, _ = _build_state(
            scope, date_from=date_from, date_to=date_to,
            branch_id=branch_id, region_key=region_key, timings=timings,
        )
    cohort_started = perf_counter()
    if cohort is None:
        members = _detail_members_for_status(
            state, status=normalized_status, date_from=date_from,
            date_to=date_to, tariff=normalized_tariff,
        )
    _record_timing(
        timings,
        "cohorte",
        cohort_started,
    )

    count = len(members)
    total_pages = max(
        1,
        ceil(count / safe_page_size),
    )
    safe_page = min(
        safe_page,
        total_pages,
    )
    start = (
        (safe_page - 1)
        * safe_page_size
    )
    page_rows = members[
        start:start + safe_page_size
    ]

    serialization_started = perf_counter()
    serialized_rows = [
        _serialize_cohort_member(cohort, member, period_start, date_to)
        if cohort is not None else
        _serialize_member(state, member, date_from=period_start, date_to=date_to)
        for member in page_rows
    ]
    _record_timing(
        timings,
        "serializacion",
        serialization_started,
    )
    _record_timing(
        timings,
        "total",
        total_started,
    )

    title = BASE_HEALTH_MEMBER_TITLES[
        normalized_status
    ]
    if (
        normalized_status
        == BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS
        and normalized_tariff
    ):
        title = f"{title}: {normalized_tariff}"

    return {
        "status": normalized_status,
        "title": title,
        "count": count,
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
        "rows": serialized_rows,
    }



def attendance_base_health_members_export(
    scope: SportsAnalysisScope,
    *,
    date_from: date,
    date_to: date,
    branch_id: int | None,
    region_key: str | None,
    status: str,
    tariff: str | None = None,
):
    normalized_status = str(
        status or ""
    ).strip().upper()
    if normalized_status not in (
        BASE_HEALTH_MEMBER_STATUSES
    ):
        raise SportsAnalysisValidationError(
            "status de Salud de la base inválido."
        )

    normalized_tariff = _clean_text(tariff)
    if (
        normalized_tariff
        and normalized_status
        != BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS
    ):
        raise SportsAnalysisValidationError(
            "tariff sólo aplica a otros accesos activos."
        )

    cohort = None
    if normalized_status in RETENTION_COHORT_BUCKETS:
        cohort = _build_retention_cohort(
            scope, date_from=date_from, date_to=date_to,
            branch_id=branch_id, region_key=region_key,
        )
        members = cohort.groups[normalized_status]
        rows = [
            {**_serialize_cohort_member(cohort, member, date_from + timedelta(days=1), date_to),
             "phone": member.phone}
            for member in members
        ]
    else:
        if normalized_status in MONTHLY_VISIT_DETAIL_BUCKETS:
            _validate_date_range(date_from, date_to)
            date_from = date_to.replace(day=1)
        elif normalized_status in RETENTION_BUCKETS:
            _validate_date_range(date_from, date_to)
            date_from = date_to - timedelta(days=RETENTION_WINDOW_DAYS - 1)

        state, _ = _build_state(
            scope, date_from=date_from, date_to=date_to,
            branch_id=branch_id, region_key=region_key,
        )
        members = _detail_members_for_status(
            state, status=normalized_status, date_from=date_from,
            date_to=date_to, tariff=normalized_tariff,
        )
        rows = [
            _serialize_member_export(state, member, date_from=date_from, date_to=date_to)
            for member in members
        ]

    columns = (
        [
            {"key": "name", "label": "Socio"},
            {"key": "id_socio", "label": "ID socio"},
            {"key": "pin", "label": "PIN"},
            {"key": "phone", "label": "Teléfono"},
            {"key": "branch_name", "label": "Sucursal"},
            {"key": "member_since", "label": "Alta"},
            {"key": "tariff", "label": "Tarifa"},
        ]
        if normalized_status
        == BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS
        else [
            {"key": "name", "label": "Socio"},
            {"key": "id_socio", "label": "ID socio"},
            {"key": "pin", "label": "PIN"},
            {"key": "phone", "label": "Teléfono"},
            {"key": "branch_name", "label": "Sucursal"},
            {"key": "member_since", "label": "Alta"},
            {"key": "visit_count", "label": "Visitas"},
            {
                "key": "last_visit_date",
                "label": "Última visita",
            },
            {
                "key": "days_since_last_visit",
                "label": "Días sin venir",
            },
            {
                "key": "frequency_per_week",
                "label": "Frecuencia/semana",
            },
        ]
    )

    if cohort is not None:
        for column_spec in columns:
            if column_spec["key"] == "visit_count":
                column_spec["label"] = "Visitas posteriores"
            elif column_spec["key"] == "branch_name":
                column_spec["label"] = "Sucursal al detectar"
            elif column_spec["key"] == "phone":
                column_spec["label"] = "Teléfono al detectar"
        columns.insert(6, {"key": "cohort_initial_visits", "label": "Visitas al detectar (30 días)"})
        columns.insert(7, {"key": "cohort_initial_last_visit", "label": "Última visita al detectar"})
    output = build_attendance_workbook(
        columns=columns,
        rows=rows,
        sheet_name="Salud de la base",
    )
    date_fragment = (
        date_from.isoformat()
        if date_from == date_to
        else (
            f"{date_from.isoformat()}_"
            f"{date_to.isoformat()}"
        )
    )
    filename = (
        "salud_base_"
        f"{normalized_status.lower()}_"
        f"{date_fragment}.xlsx"
    )
    return output, filename


def _detail_members_for_status(
    state: _BaseHealthState,
    *,
    status: str,
    date_from: date,
    date_to: date,
    tariff: str | None = None,
) -> list[_EligibleMember]:
    if status == BASE_HEALTH_STATUS_OTHER_ACTIVE_ACCESS:
        members = [
            member
            for member in state.other_active_members.values()
            if (
                tariff is None
                or (member.tariff or "Sin tarifa") == tariff
            )
        ]
    else:
        members = [
            member
            for member
            in state.eligible_members.values()
            if _member_matches_detail_status(
                state,
                member,
                status=status,
                date_from=date_from,
                date_to=date_to,
            )
        ]

    members.sort(
        key=lambda member: (
            member.branch_name.casefold(),
            (member.name or "").casefold(),
            member.id_socio,
        )
    )
    return members


def _member_matches_detail_status(
    state: _BaseHealthState,
    member: _EligibleMember,
    *,
    status: str,
    date_from: date,
    date_to: date,
) -> bool:
    if status in MONTHLY_VISIT_DETAIL_BUCKETS:
        stats = state.member_visit_stats.get(member.id_socio)
        count = stats.visit_count if stats else 0
        if status == "MONTHLY_VISITS_0_2":
            matches = 0 <= count <= 2
        elif status == "MONTHLY_VISITS_3_9":
            matches = 3 <= count <= 9
        else:
            matches = _monthly_visit_status(stats) == status
        return _member_is_active_on(member, date_to) and matches
    if status in RETENTION_BUCKETS:
        return _retention_status(state, member, date_to) == status

    has_visit = (
        member.id_socio
        in state.visited_member_ids
    )

    if status in BASE_HEALTH_ACTIVATION_STATUSES:
        return _member_matches_activation_status(
            state,
            member,
            status=status,
            date_from=date_from,
            date_to=date_to,
        )

    if status == BASE_HEALTH_STATUS_WITH_VISIT:
        return has_visit
    if status == BASE_HEALTH_STATUS_WITHOUT_VISIT:
        return not has_visit

    last_visit = (
        state.last_known_visit_by_member.get(
            member.id_socio
        )
    )
    days_since_last_visit = (
        max(
            0,
            (date_to - last_visit).days,
        )
        if last_visit is not None
        else None
    )

    if status == BASE_HEALTH_STATUS_FOLLOW_UP:
        if not _member_is_active_on(
            member,
            date_to,
        ):
            return False
        frequency = _member_weekly_frequency(
            member,
            state.member_visit_stats.get(
                member.id_socio
            ),
            date_from=date_from,
            date_to=date_to,
        )
        return (
            (
                days_since_last_visit is not None
                and days_since_last_visit >= 14
            )
            or frequency < 1
        )

    if status == BASE_HEALTH_STATUS_RECENCY_14_PLUS:
        return (
            days_since_last_visit is not None
            and days_since_last_visit >= 14
        )
    if status == BASE_HEALTH_STATUS_RECENCY_0_7:
        return (
            days_since_last_visit is not None
            and days_since_last_visit <= 7
        )
    if status == BASE_HEALTH_STATUS_RECENCY_8_14:
        return (
            days_since_last_visit is not None
            and 8 <= days_since_last_visit <= 14
        )
    if status == BASE_HEALTH_STATUS_RECENCY_15_21:
        return (
            days_since_last_visit is not None
            and 15 <= days_since_last_visit <= 21
        )
    if status == BASE_HEALTH_STATUS_RECENCY_22_PLUS:
        return (
            days_since_last_visit is not None
            and days_since_last_visit >= 22
        )
    if status == BASE_HEALTH_STATUS_RECENCY_NO_RECORDED:
        return last_visit is None

    frequency = _member_weekly_frequency(
        member,
        state.member_visit_stats.get(
            member.id_socio
        ),
        date_from=date_from,
        date_to=date_to,
    )
    if status == BASE_HEALTH_STATUS_FREQUENCY_ZERO:
        return not has_visit
    if status == BASE_HEALTH_STATUS_FREQUENCY_LT_1:
        return 0 < frequency < 1
    if status == BASE_HEALTH_STATUS_FREQUENCY_1_1_99:
        return 1 <= frequency < 2
    if status == BASE_HEALTH_STATUS_FREQUENCY_2_2_99:
        return 2 <= frequency < 3
    if status == BASE_HEALTH_STATUS_FREQUENCY_GTE_3:
        return frequency >= 3

    return False


def _member_matches_activation_status(
    state: _BaseHealthState,
    member: _EligibleMember,
    *,
    status: str,
    date_from: date,
    date_to: date,
) -> bool:
    member_since = member.member_since
    if (
        member_since is None
        or member_since < date_from
        or member_since > date_to
    ):
        return False

    stats = state.member_visit_stats.get(
        member.id_socio
    )
    if stats is None:
        days_since_signup = (
            date_to - member_since
        ).days
        if (
            status
            == BASE_HEALTH_STATUS_ACTIVATION_NO_FIRST_VISIT
        ):
            return days_since_signup >= 7
        if (
            status
            == BASE_HEALTH_STATUS_ACTIVATION_RECENT_NO_VISIT
        ):
            return days_since_signup < 7
        return False

    days_to_first_visit = (
        stats.first_visit_date - member_since
    ).days
    if status == BASE_HEALTH_STATUS_ACTIVATION_SAME_DAY:
        return days_to_first_visit <= 0
    if status == BASE_HEALTH_STATUS_ACTIVATION_1_3:
        return 1 <= days_to_first_visit <= 3
    if status == BASE_HEALTH_STATUS_ACTIVATION_4_7:
        return 4 <= days_to_first_visit <= 7
    if status == BASE_HEALTH_STATUS_ACTIVATION_8_PLUS:
        return days_to_first_visit > 7
    return False



def _build_state(
    scope: SportsAnalysisScope,
    *,
    date_from: date,
    date_to: date,
    branch_id: int | None,
    region_key: str | None,
    timings: dict[str, float] | None = None,
    include_historical_visits: bool = True,
) -> tuple[_BaseHealthState, tuple[int, ...]]:
    scope_started = perf_counter()
    _validate_date_range(
        date_from,
        date_to,
    )

    branches = scoped_branch_catalog(scope)
    effective_branch_ids = (
        _effective_branch_ids(
            branches,
            branch_id=branch_id,
            region_key=region_key,
        )
    )
    _record_timing(
        timings,
        "scope",
        scope_started,
    )

    eligible_started = perf_counter()
    (
        eligible_members,
        other_active_members,
        snapshot_dates,
    ) = _load_eligible_members(
        effective_branch_ids,
        date_from=date_from,
        date_to=date_to,
    )
    _record_timing(
        timings,
        "socios_activos",
        eligible_started,
    )

    if not eligible_members:
        if timings is not None:
            timings["visitas_periodo"] = 0.0
            timings["historico"] = 0.0
        return (
            _BaseHealthState(
                eligible_members={},
                visited_member_ids=frozenset(),
                snapshot_dates=snapshot_dates,
                total_visits_checked=0,
                resolved_visits=0,
                member_visit_stats={},
                last_known_visit_by_member={},
                other_active_members=(
                    other_active_members
                ),
            ),
            effective_branch_ids,
        )

    if timings is not None:
        timings["visitas_consulta"] = 0.0
        timings["visitas_identidad"] = 0.0
        timings["visitas_fallback"] = 0.0

    period_visits_started = perf_counter()
    (
        member_visit_stats,
        total_visits_checked,
        resolved_visits,
    ) = _load_member_visit_stats(
        tuple(scope.allowed_branch_ids),
        date_from=date_from,
        date_to=date_to,
        timings=timings,
    )
    _record_timing(
        timings,
        "visitas_periodo",
        period_visits_started,
    )

    last_known_visit_by_member = {
        id_socio: stats.last_visit_date
        for id_socio, stats
        in member_visit_stats.items()
    }
    if timings is not None:
        timings["historico_identidad"] = 0.0
        timings["historico_visitas"] = 0.0

    historical_started = perf_counter()
    if include_historical_visits:
        last_known_visit_by_member.update(
            _load_historical_last_visits(
                eligible_members,
                member_visit_stats,
                date_before=date_from,
                timings=timings,
            )
        )
    _record_timing(
        timings,
        "historico",
        historical_started,
    )
    return (
        _BaseHealthState(
            eligible_members=eligible_members,
            visited_member_ids=frozenset(
                member_visit_stats
            ),
            snapshot_dates=snapshot_dates,
            total_visits_checked=(
                total_visits_checked
            ),
            resolved_visits=resolved_visits,
            member_visit_stats=member_visit_stats,
            last_known_visit_by_member=(
                last_known_visit_by_member
            ),
            other_active_members=(
                other_active_members
            ),
        ),
        effective_branch_ids,
    )


def _load_eligible_members(
    branch_ids: tuple[int, ...],
    *,
    date_from: date,
    date_to: date,
) -> tuple[
    dict[str, _EligibleMember],
    dict[str, _EligibleMember],
    tuple[date, ...],
]:
    if not branch_ids:
        return {}, {}, ()

    snapshot_rows = (
        db.session.query(
            SociosActivosSnapshotORM.id,
            SociosActivosSnapshotORM.cutoff_date,
        )
        .filter(
            SociosActivosSnapshotORM.report_type_key
            == "socios_activos",
            SociosActivosSnapshotORM.snapshot_kind
            == "daily",
            SociosActivosSnapshotORM.is_canonical
            .is_(True),
            SociosActivosSnapshotORM.cutoff_date
            .between(
                date_from,
                date_to,
            ),
        )
        .order_by(
            SociosActivosSnapshotORM.cutoff_date,
            SociosActivosSnapshotORM.captured_at,
            SociosActivosSnapshotORM.id,
        )
        .all()
    )

    baseline = (
        db.session.query(
            SociosActivosSnapshotORM.id,
            SociosActivosSnapshotORM.cutoff_date,
        )
        .filter(
            SociosActivosSnapshotORM.report_type_key
            == "socios_activos",
            SociosActivosSnapshotORM.snapshot_kind
            == "daily",
            SociosActivosSnapshotORM.is_canonical
            .is_(True),
            SociosActivosSnapshotORM.cutoff_date
            <= date_from,
        )
        .order_by(
            SociosActivosSnapshotORM.cutoff_date
            .desc(),
            SociosActivosSnapshotORM.captured_at
            .desc(),
            SociosActivosSnapshotORM.id.desc(),
        )
        .first()
    )

    snapshots: dict[int, date] = {}
    if baseline is not None:
        snapshots[
            int(_row_value(baseline, "id", 0))
        ] = _row_value(
            baseline,
            "cutoff_date",
            1,
        )

    for row in snapshot_rows:
        snapshots[
            int(_row_value(row, "id", 0))
        ] = _row_value(
            row,
            "cutoff_date",
            1,
        )

    if not snapshots:
        return {}, {}, ()

    rows = (
        db.session.query(
            SociosActivosSnapshotRowORM.id_socio,
            SociosActivosSnapshotRowORM.pin,
            SociosActivosSnapshotRowORM.nombre,
            SociosActivosSnapshotRowORM
            .fecha_ingreso_local,
            SociosActivosSnapshotORM.cutoff_date,
            TrackBranchCatalogORM.sucursal_id,
            TrackBranchCatalogORM.track_label,
            SociosActivosSnapshotRowORM
            .fecha_vencimiento_date,
            SociosActivosSnapshotRowORM.aplica_kpi,
            SociosActivosSnapshotRowORM.tarifa,
            SociosActivosSnapshotRowORM.telefono_digits,
        )
        .join(
            SociosActivosSnapshotORM,
            SociosActivosSnapshotORM.id
            == SociosActivosSnapshotRowORM
            .snapshot_id,
        )
        .join(
            TrackBranchAliasORM,
            (
                TrackBranchAliasORM.raw_branch_name
                == SociosActivosSnapshotRowORM
                .sucursal_raw
            )
            & (
                TrackBranchAliasORM.source_family
                == GASCA_SOURCE_FAMILY
            )
            & (
                TrackBranchAliasORM.is_active
                .is_(True)
            ),
        )
        .join(
            TrackBranchCatalogORM,
            TrackBranchCatalogORM.sucursal_canon
            == TrackBranchAliasORM.sucursal_canon,
        )
        .filter(
            SociosActivosSnapshotRowORM.snapshot_id
            .in_(tuple(snapshots)),
            TrackBranchCatalogORM.sucursal_id
            .in_(branch_ids),
            SociosActivosSnapshotRowORM
            .fecha_vencimiento_date
            >= date_from,
            or_(
                SociosActivosSnapshotRowORM
                .fecha_ingreso_local.is_(None),
                func.date(
                    SociosActivosSnapshotRowORM
                    .fecha_ingreso_local
                )
                <= date_to,
            ),
        )
        .distinct(
            SociosActivosSnapshotRowORM.id_socio
        )
        .order_by(
            SociosActivosSnapshotRowORM.id_socio,
            SociosActivosSnapshotORM.cutoff_date.desc(),
            SociosActivosSnapshotORM.captured_at.desc(),
            SociosActivosSnapshotORM.id.desc(),
            SociosActivosSnapshotRowORM.id.desc(),
        )
        .all()
    )

    members: dict[str, _EligibleMember] = {}
    other_active_members: dict[
        str,
        _EligibleMember,
    ] = {}
    for row in rows:
        id_socio = _clean_text(
            _row_value(
                row,
                "id_socio",
                0,
            )
        )
        pin = _clean_text(
            _row_value(
                row,
                "pin",
                1,
            )
        )
        if not id_socio or not pin:
            continue

        ingreso = _row_value(
            row,
            "fecha_ingreso_local",
            3,
        )
        member_since = (
            ingreso.date()
            if ingreso is not None
            else None
        )
        branch_id = int(
            _row_value(
                row,
                "sucursal_id",
                5,
            )
        )
        snapshot_date = _row_value(
            row,
            "cutoff_date",
            4,
        )

        member = _EligibleMember(
            id_socio=id_socio,
            pin=pin,
            name=_clean_text(
                _row_value(
                    row,
                    "nombre",
                    2,
                )
            ),
            branch_id=branch_id,
            branch_name=(
                _clean_text(
                    _row_value(
                        row,
                        "track_label",
                        6,
                    )
                )
                or str(branch_id)
            ),
            member_since=member_since,
            expiration_date=_row_value(
                row,
                "fecha_vencimiento_date",
                7,
            ),
            snapshot_date=snapshot_date,
            applies_kpi=bool(
                _row_value(
                    row,
                    "aplica_kpi",
                    8,
                )
            ),
            tariff=_clean_text(
                _row_value(
                    row,
                    "tarifa",
                    9,
                )
            ),
            phone=_clean_text(
                _row_value(
                    row,
                    "telefono_digits",
                    10,
                )
            ),
        )

        if member.applies_kpi:
            members[id_socio] = member
        else:
            other_active_members[
                id_socio
            ] = member

    snapshot_dates = tuple(
        sorted(set(snapshots.values()))
    )
    return (
        members,
        other_active_members,
        snapshot_dates,
    )


def _load_member_visit_stats(
    branch_ids: tuple[int, ...],
    *,
    date_from: date,
    date_to: date,
    timings: dict[str, float] | None = None,
) -> tuple[
    dict[str, _MemberVisitStats],
    int,
    int,
]:
    if not branch_ids:
        return {}, 0, 0

    visit_count = func.count(
        WarehouseAttendanceVisitORM.id
    ).label("visit_count")

    visits_query_started = perf_counter()
    rows = (
        db.session.query(
            WarehouseAttendanceVisitORM.member_pin,
            WarehouseAttendanceVisitORM.member_since,
            WarehouseAttendanceVisitORM.business_date,
            WarehouseAttendanceVisitORM.sucursal_id,
            WarehouseAttendanceVisitORM
            .source_first_name,
            WarehouseAttendanceVisitORM
            .source_last_name,
            visit_count,
        )
        .filter(
            WarehouseAttendanceVisitORM.sucursal_id
            .in_(branch_ids),
            WarehouseAttendanceVisitORM.business_date
            .between(
                date_from,
                date_to,
            ),
            WarehouseAttendanceVisitORM.attendance_type
            == "SOCIO",
            WarehouseAttendanceVisitORM.member_pin
            .isnot(None),
        )
        .group_by(
            WarehouseAttendanceVisitORM.member_pin,
            WarehouseAttendanceVisitORM.member_since,
            WarehouseAttendanceVisitORM.business_date,
            WarehouseAttendanceVisitORM.sucursal_id,
            WarehouseAttendanceVisitORM
            .source_first_name,
            WarehouseAttendanceVisitORM
            .source_last_name,
        )
        .all()
    )
    _record_timing(
        timings,
        "visitas_consulta",
        visits_query_started,
    )

    exact_identity_started = perf_counter()
    exact_keys = (
        db.session.query(
            WarehouseAttendanceVisitORM.member_pin.label(
                "pin"
            ),
            WarehouseAttendanceVisitORM.member_since.label(
                "member_since"
            ),
        )
        .filter(
            WarehouseAttendanceVisitORM.sucursal_id
            .in_(branch_ids),
            WarehouseAttendanceVisitORM.business_date
            .between(
                date_from,
                date_to,
            ),
            WarehouseAttendanceVisitORM.attendance_type
            == "SOCIO",
            WarehouseAttendanceVisitORM.member_pin
            .isnot(None),
            WarehouseAttendanceVisitORM.member_since
            .isnot(None),
        )
        .distinct()
        .subquery()
    )

    exact_rows = (
        db.session.query(
            exact_keys.c.pin,
            exact_keys.c.member_since,
            func.count(
                func.distinct(
                    SociosActivosSnapshotRowORM.id_socio
                )
            ).label("candidate_count"),
            func.min(
                SociosActivosSnapshotRowORM.id_socio
            ).label("id_socio"),
        )
        .join(
            SociosActivosSnapshotRowORM,
            (
                SociosActivosSnapshotRowORM.pin
                == exact_keys.c.pin
            )
            & (
                func.date(
                    SociosActivosSnapshotRowORM
                    .fecha_ingreso_local
                )
                == exact_keys.c.member_since
            ),
        )
        .join(
            SociosActivosSnapshotORM,
            SociosActivosSnapshotORM.id
            == SociosActivosSnapshotRowORM.snapshot_id,
        )
        .filter(
            SociosActivosSnapshotORM.report_type_key
            == "socios_activos",
            SociosActivosSnapshotORM.snapshot_kind
            == "daily",
            SociosActivosSnapshotORM.is_canonical
            .is_(True),
        )
        .group_by(
            exact_keys.c.pin,
            exact_keys.c.member_since,
        )
        .all()
    )

    exact_map = {
        (
            _clean_text(
                _row_value(
                    row,
                    "pin",
                    0,
                )
            ),
            _row_value(
                row,
                "member_since",
                1,
            ),
        ): str(
            _row_value(
                row,
                "id_socio",
                3,
            )
        ).strip()
        for row in exact_rows
        if int(
            _row_value(
                row,
                "candidate_count",
                2,
            )
            or 0
        ) == 1
        and _row_value(
            row,
            "id_socio",
            3,
        )
    }

    _record_timing(
        timings,
        "visitas_identidad",
        exact_identity_started,
    )

    member_visit_stats: dict[
        str,
        _MemberVisitStats,
    ] = {}
    total_visits = 0
    resolved_visits = 0
    fallback_probes = []
    fallback_counts: dict[int, int] = {}

    for index, row in enumerate(
        rows,
        start=1,
    ):
        count = int(
            _row_value(
                row,
                "visit_count",
                6,
            )
            or 0
        )
        total_visits += count
        business_date = _row_value(
            row,
            "business_date",
            2,
        )

        key = (
            _clean_text(
                _row_value(
                    row,
                    "member_pin",
                    0,
                )
            ),
            _row_value(
                row,
                "member_since",
                1,
            ),
        )
        exact_id = exact_map.get(key)

        if exact_id:
            _record_member_visits(
                member_visit_stats,
                id_socio=exact_id,
                visit_count=count,
                business_date=business_date,
            )
            resolved_visits += count
            continue

        fallback_counts[index] = count
        fallback_probes.append(
            SimpleNamespace(
                id=index,
                attendance_type="SOCIO",
                member_pin=_row_value(
                    row,
                    "member_pin",
                    0,
                ),
                member_since=_row_value(
                    row,
                    "member_since",
                    1,
                ),
                business_date=business_date,
                sucursal_id=_row_value(
                    row,
                    "sucursal_id",
                    3,
                ),
                source_first_name=_row_value(
                    row,
                    "source_first_name",
                    4,
                ),
                source_last_name=_row_value(
                    row,
                    "source_last_name",
                    5,
                ),
            )
        )

    if fallback_probes:
        fallback_started = perf_counter()
        resolutions = resolve_attendance_identities(
            fallback_probes,
            session=db.session,
            chunk_size=IDENTITY_BATCH_SIZE,
            timings=timings,
        )

        _record_timing(
            timings,
            "visitas_fallback",
            fallback_started,
        )

        for probe in fallback_probes:
            resolution = resolutions.get(
                int(probe.id)
            )
            if (
                resolution is None
                or not resolution.id_socio
            ):
                continue

            count = fallback_counts.get(
                int(probe.id),
                0,
            )
            _record_member_visits(
                member_visit_stats,
                id_socio=str(
                    resolution.id_socio
                ).strip(),
                visit_count=count,
                business_date=probe.business_date,
            )
            resolved_visits += count

    return (
        member_visit_stats,
        total_visits,
        resolved_visits,
    )


def _record_member_visits(
    stats: dict[str, _MemberVisitStats],
    *,
    id_socio: str,
    visit_count: int,
    business_date: date,
) -> None:
    current = stats.get(id_socio)
    if current is None:
        stats[id_socio] = _MemberVisitStats(
            visit_count=visit_count,
            first_visit_date=business_date,
            last_visit_date=business_date,
        )
        return

    stats[id_socio] = _MemberVisitStats(
        visit_count=(
            current.visit_count + visit_count
        ),
        first_visit_date=min(
            current.first_visit_date,
            business_date,
        ),
        last_visit_date=max(
            current.last_visit_date,
            business_date,
        ),
    )

def _has_historical_attendance_before(
    date_before: date,
) -> bool:
    row = (
        db.session.query(
            WarehouseAttendanceVisitORM.id
        )
        .filter(
            WarehouseAttendanceVisitORM.attendance_type
            == "SOCIO",
            WarehouseAttendanceVisitORM.business_date
            < date_before,
        )
        .limit(1)
        .first()
    )
    return row is not None



def _load_historical_last_visits(
    eligible_members: dict[
        str,
        _EligibleMember,
    ],
    member_visit_stats: dict[
        str,
        _MemberVisitStats,
    ],
    *,
    date_before: date,
    timings: dict[str, float] | None = None,
) -> dict[str, date]:
    if not _has_historical_attendance_before(
        date_before
    ):
        return {}

    candidates = [
        member
        for member in eligible_members.values()
        if (
            member.id_socio
            not in member_visit_stats
            and member.member_since is not None
        )
    ]
    if not candidates:
        return {}

    requested_keys = {
        (
            member.pin,
            member.member_since,
        )
        for member in candidates
    }

    exact_map: dict[
        tuple[str, date],
        str,
    ] = {}

    keys_list = list(requested_keys)
    historical_identity_started = perf_counter()
    for start in range(
        0,
        len(keys_list),
        IDENTITY_BATCH_SIZE,
    ):
        chunk = keys_list[
            start : start + IDENTITY_BATCH_SIZE
        ]

        rows = _load_historical_identity_rows(chunk)

        for row in rows:
            candidate_count = int(
                _row_value(
                    row,
                    "candidate_count",
                    2,
                )
                or 0
            )
            id_socio = _clean_text(
                _row_value(
                    row,
                    "id_socio",
                    3,
                )
            )
            pin = _clean_text(
                _row_value(
                    row,
                    "pin",
                    0,
                )
            )
            member_since = _row_value(
                row,
                "member_since",
                1,
            )
            if (
                candidate_count == 1
                and id_socio
                and pin
                and member_since
            ):
                exact_map[
                    (
                        pin,
                        member_since,
                    )
                ] = id_socio

    _record_timing(
        timings,
        "historico_identidad",
        historical_identity_started,
    )

    if not exact_map:
        return {}

    last_visits: dict[str, date] = {}
    exact_keys = list(exact_map)
    historical_visits_started = perf_counter()

    for start in range(
        0,
        len(exact_keys),
        IDENTITY_BATCH_SIZE,
    ):
        chunk = exact_keys[
            start : start + IDENTITY_BATCH_SIZE
        ]

        batch_number = (
            start // IDENTITY_BATCH_SIZE
        ) + 1
        batch_started = perf_counter()
        rows = _load_historical_last_visit_rows(
            chunk,
            date_before=date_before,
        )
        _record_timing(
            timings,
            f"hist_q{batch_number}",
            batch_started,
        )

        for row in rows:
            pin = _clean_text(
                _row_value(
                    row,
                    "member_pin",
                    0,
                )
            )
            member_since = _row_value(
                row,
                "member_since",
                1,
            )
            last_visit_date = _row_value(
                row,
                "last_visit_date",
                2,
            )
            id_socio = exact_map.get(
                (
                    pin,
                    member_since,
                )
            )
            if (
                id_socio
                and last_visit_date is not None
            ):
                current = last_visits.get(
                    id_socio
                )
                if (
                    current is None
                    or last_visit_date > current
                ):
                    last_visits[
                        id_socio
                    ] = last_visit_date

    _record_timing(
        timings,
        "historico_visitas",
        historical_visits_started,
    )

    return last_visits



def _load_historical_identity_rows(
    keys: list[tuple[str, date]],
):
    row = SociosActivosSnapshotRowORM
    snapshot = SociosActivosSnapshotORM
    requested_keys = values(
        column("pin", row.pin.type),
        column("member_since", Date()),
        name="requested_identities",
    ).data(keys)
    member_since = func.date(row.fecha_ingreso_local)

    # Aggregate every canonical candidate for each identity. A LIMIT or
    # selecting only the latest snapshot would hide ambiguous identities.
    candidates = (
        select(
            row.pin,
            member_since.label("member_since"),
            func.count(func.distinct(row.id_socio)).label(
                "candidate_count"
            ),
            func.min(row.id_socio).label("id_socio"),
        )
        .select_from(row)
        .join(snapshot, snapshot.id == row.snapshot_id)
        .where(
            row.pin == requested_keys.c.pin,
            member_since == requested_keys.c.member_since,
            snapshot.report_type_key == "socios_activos",
            snapshot.snapshot_kind == "daily",
            snapshot.is_canonical.is_(True),
        )
        .group_by(row.pin, member_since)
        .correlate(requested_keys)
        .lateral("identity_candidates")
    )
    statement = (
        select(
            candidates.c.pin,
            candidates.c.member_since,
            candidates.c.candidate_count,
            candidates.c.id_socio,
        )
        .select_from(requested_keys.join(candidates, true()))
    )
    return db.session.execute(statement).all()


def _load_historical_last_visit_rows(
    keys: list[tuple[str, date]],
    *,
    date_before: date,
):
    requested_keys = values(
        column(
            "member_pin",
            String(64),
        ),
        column(
            "member_since",
            Date(),
        ),
        name="requested_keys",
    ).data(keys)

    return (
        db.session.query(
            WarehouseAttendanceVisitORM.member_pin,
            WarehouseAttendanceVisitORM.member_since,
            WarehouseAttendanceVisitORM.business_date.label(
                "last_visit_date"
            ),
        )
        .join(
            requested_keys,
            (
                WarehouseAttendanceVisitORM.member_pin
                == requested_keys.c.member_pin
            )
            & (
                WarehouseAttendanceVisitORM.member_since
                == requested_keys.c.member_since
            ),
        )
        .filter(
            WarehouseAttendanceVisitORM.attendance_type
            == "SOCIO",
            WarehouseAttendanceVisitORM.business_date
            < date_before,
        )
        .distinct(
            WarehouseAttendanceVisitORM.member_pin,
            WarehouseAttendanceVisitORM.member_since,
        )
        .order_by(
            WarehouseAttendanceVisitORM.member_pin,
            WarehouseAttendanceVisitORM.member_since,
            WarehouseAttendanceVisitORM.business_date
            .desc(),
        )
        .all()
    )


def _serialize_member(
    state: _BaseHealthState,
    member: _EligibleMember,
    *,
    date_from: date,
    date_to: date,
) -> dict[str, Any]:
    visit_stats = state.member_visit_stats.get(
        member.id_socio
    )
    last_visit = (
        state.last_known_visit_by_member.get(
            member.id_socio
        )
    )
    days_since_last_visit = (
        max(
            0,
            (date_to - last_visit).days,
        )
        if last_visit is not None
        else None
    )
    frequency = _member_weekly_frequency(
        member,
        visit_stats,
        date_from=date_from,
        date_to=date_to,
    )

    return {
        "id_socio": member.id_socio,
        "name": member.name,
        "branch_id": member.branch_id,
        "branch_name": member.branch_name,
        "pin": member.pin,
        "member_since": (
            member.member_since.isoformat()
            if member.member_since
            else None
        ),
        "has_visit": (
            member.id_socio
            in state.visited_member_ids
        ),
        "visit_count": (
            visit_stats.visit_count
            if visit_stats is not None
            else 0
        ),
        "last_visit_date": (
            last_visit.isoformat()
            if last_visit is not None
            else None
        ),
        "days_since_last_visit": (
            days_since_last_visit
        ),
        "frequency_per_week": round(
            frequency,
            2,
        ),
        "tariff": member.tariff,
    }




def _serialize_member_export(
    state: _BaseHealthState,
    member: _EligibleMember,
    *,
    date_from: date,
    date_to: date,
) -> dict[str, Any]:
    row = _serialize_member(
        state,
        member,
        date_from=date_from,
        date_to=date_to,
    )
    return {
        **row,
        "phone": member.phone,
    }


def _monthly_visit_status(visit_stats: _MemberVisitStats | None) -> str:
    visit_count = visit_stats.visit_count if visit_stats is not None else 0
    if visit_count == 0:
        return "MONTHLY_VISITS_0"
    if visit_count <= 3:
        return "MONTHLY_VISITS_1_3"
    if visit_count <= 9:
        return "MONTHLY_VISITS_4_9"
    return "MONTHLY_VISITS_10_PLUS"


def _retention_status(
    state: _BaseHealthState, member: _EligibleMember, cutoff: date,
) -> str | None:
    stats = state.member_visit_stats.get(member.id_socio)
    if not _member_is_active_on(member, cutoff) or not stats or not 1 <= stats.visit_count <= 3:
        return None
    if (
        member.member_since is not None
        and (cutoff - member.member_since).days >= RETENTION_MIN_MEMBERSHIP_DAYS
        and member.member_since <= stats.last_visit_date <= cutoff
        and (cutoff - stats.last_visit_date).days >= RETENTION_MIN_ABSENCE_DAYS
    ):
        return "RETENTION_CANDIDATE"
    return "RETENTION_OBSERVATION"


@dataclass(frozen=True, slots=True)
class _RetentionCohort:
    baseline: _BaseHealthState
    state: _BaseHealthState
    groups: dict[str, list[_EligibleMember]]


def _build_retention_cohort(
    scope: SportsAnalysisScope, *, date_from: date, date_to: date,
    branch_id: int | None, region_key: str | None,
) -> _RetentionCohort:
    # date_from is the detection cutoff, not the first day of follow-up.
    if not 1 <= (date_to - date_from).days <= 30:
        raise SportsAnalysisValidationError(
            "La evaluación debe estar entre 1 y 30 días después del corte de detección."
        )
    baseline, effective_branch_ids = _build_state(
        scope, date_from=date_from - timedelta(days=RETENTION_WINDOW_DAYS - 1),
        date_to=date_from, branch_id=branch_id, region_key=region_key,
        include_historical_visits=False,
    )
    eligible_at_end, _, snapshot_dates = _load_eligible_members(
        effective_branch_ids,
        date_from=date_to - timedelta(days=RETENTION_WINDOW_DAYS - 1),
        date_to=date_to,
    )
    if not baseline.snapshot_dates or not snapshot_dates:
        raise SportsAnalysisValidationError("No hay snapshots de socios activos para ambos cortes.")
    groups = {key: [] for key in RETENTION_COHORT_BUCKETS}
    candidates = [
        member for member in baseline.eligible_members.values()
        if _retention_status(baseline, member, date_from) == "RETENTION_CANDIDATE"
    ]
    post_stats, checked, resolved = _load_member_visit_stats(
        tuple(scope.allowed_branch_ids), date_from=date_from + timedelta(days=1), date_to=date_to,
    )
    if candidates and (not checked or not resolved):
        raise SportsAnalysisValidationError("No hay registros de asistencia identificados para evaluar el retorno en el periodo.")
    # Keep the cohort anchored to the detection branch and ID; never expose
    # later branch data outside the selected scope.
    cohort_members = {member.id_socio: member for member in candidates}
    visits = {key: stat for key, stat in post_stats.items() if key in cohort_members}
    last_known = {}
    for member in candidates:
        key = member.id_socio
        initial = baseline.member_visit_stats[key]
        subsequent = visits.get(key)
        last_known[key] = max(initial.last_visit_date, subsequent.last_visit_date) if subsequent else initial.last_visit_date
        end_member = eligible_at_end.get(key)
        if end_member is None or not _member_is_active_on(end_member, date_to):
            status = "COHORT_OUTSIDE_BASE"
        elif subsequent is None or subsequent.visit_count == 0:
            status = "COHORT_NO_RETURN"
        elif subsequent.visit_count <= 3:
            status = "COHORT_RETURN_LOW"
        else:
            status = "COHORT_RETURN_4_PLUS"
        groups[status].append(member)
    for members in groups.values():
        members.sort(key=lambda m: (m.branch_name.casefold(), (m.name or "").casefold(), m.id_socio))
    state = _BaseHealthState(
        eligible_members=cohort_members,
        visited_member_ids=frozenset(visits),
        snapshot_dates=snapshot_dates,
        total_visits_checked=checked,
        resolved_visits=resolved,
        member_visit_stats=visits,
        last_known_visit_by_member=last_known,
    )
    return _RetentionCohort(baseline=baseline, state=state, groups=groups)


def attendance_retention_cohort(
    scope: SportsAnalysisScope, *, date_from: date, date_to: date,
    branch_id: int | None, region_key: str | None,
) -> dict[str, Any]:
    cohort = _build_retention_cohort(
        scope, date_from=date_from, date_to=date_to, branch_id=branch_id, region_key=region_key,
    )
    total = sum(len(members) for members in cohort.groups.values())
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "total": total,
        "detection_snapshot_date": max(cohort.baseline.snapshot_dates).isoformat(),
        "evaluation_snapshot_date": max(cohort.state.snapshot_dates).isoformat(),
        "visits_checked": cohort.state.total_visits_checked,
        "visits_resolved": cohort.state.resolved_visits,
        "distribution": [
            {"key": status, "label": label, "count": len(cohort.groups[status]),
             "pct": round(len(cohort.groups[status]) * 100 / total, 1) if total else 0.0}
            for status, label in RETENTION_COHORT_BUCKETS.items()
        ],
    }


def _serialize_cohort_member(
    cohort: _RetentionCohort, member: _EligibleMember, date_from: date, date_to: date,
) -> dict[str, Any]:
    row = _serialize_member(cohort.state, member, date_from=date_from, date_to=date_to)
    initial = cohort.baseline.member_visit_stats[member.id_socio]
    row["cohort_initial_visits"] = initial.visit_count
    row["cohort_initial_last_visit"] = initial.last_visit_date.isoformat()
    # Use the same follow-up exposure for the whole cohort, independent
    # of a detection-time expiration date that could have been renewed.
    row["frequency_per_week"] = round(row["visit_count"] * 7 / ((date_to - date_from).days + 1), 2)
    return row


def _retention_risk_payload(
    state: _BaseHealthState, date_from: date, date_to: date,
) -> dict[str, Any] | None:
    if not state.snapshot_dates:
        return None
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "min_absence_days": RETENTION_MIN_ABSENCE_DAYS,
        "min_membership_days": RETENTION_MIN_MEMBERSHIP_DAYS,
        "distribution": _retention_distribution(state, date_to),
    }


def attendance_retention_risk(
    scope: SportsAnalysisScope, *, date_from: date, date_to: date,
    branch_id: int | None, region_key: str | None,
) -> dict[str, Any] | None:
    _validate_date_range(date_from, date_to)
    start = date_to - timedelta(days=RETENTION_WINDOW_DAYS - 1)
    state, _ = _build_state(
        scope, date_from=start, date_to=date_to,
        branch_id=branch_id, region_key=region_key,
        include_historical_visits=False,
    )
    return _retention_risk_payload(state, start, date_to)


def _retention_distribution(state: _BaseHealthState, cutoff: date) -> list[dict[str, Any]]:
    counts = dict.fromkeys(RETENTION_BUCKETS, 0)
    for member in state.eligible_members.values():
        status = _retention_status(state, member, cutoff)
        if status is not None:
            counts[status] += 1
    total = sum(counts.values())
    return [
        {
            "key": status,
            "label": label,
            "count": counts[status],
            "pct": round(counts[status] * 100 / total, 1) if total else 0.0,
        }
        for status, label in RETENTION_BUCKETS.items()
    ]


def _monthly_visit_distribution(
    state: _BaseHealthState,
    date_to: date,
) -> list[dict[str, Any]]:
    counts = dict.fromkeys(MONTHLY_VISIT_BUCKETS, 0)
    for member in state.eligible_members.values():
        if _member_is_active_on(member, date_to):
            status = _monthly_visit_status(state.member_visit_stats.get(member.id_socio))
            counts[status] += 1

    total = sum(counts.values())
    return [
        {
            "key": status,
            "label": label,
            "count": counts[status],
            "pct": round(counts[status] * 100 / total, 1) if total else 0.0,
        }
        for status, label in MONTHLY_VISIT_BUCKETS.items()
    ]


def _frequency_metrics(
    state: _BaseHealthState,
    *,
    date_from: date,
    date_to: date,
) -> dict[str, Any]:
    frequencies = [
        _member_weekly_frequency(
            member,
            state.member_visit_stats.get(
                member.id_socio
            ),
            date_from=date_from,
            date_to=date_to,
        )
        for member in state.eligible_members.values()
    ]

    average = (
        sum(frequencies) / len(frequencies)
        if frequencies
        else 0.0
    )
    median_value = (
        median(frequencies)
        if frequencies
        else 0.0
    )

    buckets = [
        {
            "key": "ZERO",
            "label": "0 visitas",
            "count": 0,
        },
        {
            "key": "LT_1",
            "label": "Menos de 1 por semana",
            "count": 0,
        },
        {
            "key": "FROM_1_TO_1_99",
            "label": "1.00 a 1.99 por semana",
            "count": 0,
        },
        {
            "key": "FROM_2_TO_2_99",
            "label": "2.00 a 2.99 por semana",
            "count": 0,
        },
        {
            "key": "GTE_3",
            "label": "3.00 o más por semana",
            "count": 0,
        },
    ]

    for value in frequencies:
        if value == 0:
            bucket_index = 0
        elif value < 1:
            bucket_index = 1
        elif value < 2:
            bucket_index = 2
        elif value < 3:
            bucket_index = 3
        else:
            bucket_index = 4
        buckets[bucket_index]["count"] += 1

    total = len(frequencies)
    distribution = [
        {
            **bucket,
            "pct": (
                round(
                    bucket["count"] * 100 / total,
                    1,
                )
                if total
                else 0.0
            ),
        }
        for bucket in buckets
    ]

    return {
        "average_per_week": round(average, 2),
        "median_per_week": round(
            float(median_value),
            2,
        ),
        "distribution": distribution,
        "less_than_one_per_week_count": (
            buckets[1]["count"]
        ),
    }


def _member_weekly_frequency(
    member: _EligibleMember,
    visit_stats: _MemberVisitStats | None,
    *,
    date_from: date,
    date_to: date,
) -> float:
    eligible_days = _member_eligible_days(
        member,
        date_from=date_from,
        date_to=date_to,
    )
    if eligible_days <= 0:
        return 0.0

    visit_count = (
        visit_stats.visit_count
        if visit_stats is not None
        else 0
    )
    return visit_count * 7 / eligible_days


def _member_eligible_days(
    member: _EligibleMember,
    *,
    date_from: date,
    date_to: date,
) -> int:
    start = max(
        date_from,
        member.member_since or date_from,
    )
    end = min(
        date_to,
        member.expiration_date,
    )
    if end < start:
        return 0
    return (end - start).days + 1



def _recency_metrics(
    state: _BaseHealthState,
    *,
    date_to: date,
) -> dict[str, Any]:
    buckets = [
        {
            "key": "DAYS_0_7",
            "label": "0–7 días",
            "count": 0,
        },
        {
            "key": "DAYS_8_14",
            "label": "8–14 días",
            "count": 0,
        },
        {
            "key": "DAYS_15_21",
            "label": "15–21 días",
            "count": 0,
        },
        {
            "key": "DAYS_22_PLUS",
            "label": "22+ días",
            "count": 0,
        },
        {
            "key": "NO_RECORDED_VISIT",
            "label": "Sin visita registrada",
            "count": 0,
        },
    ]

    members_14_plus = 0

    for member in state.eligible_members.values():
        last_visit = (
            state.last_known_visit_by_member.get(
                member.id_socio
            )
        )

        if last_visit is None:
            buckets[4]["count"] += 1
            continue

        days = max(
            0,
            (date_to - last_visit).days,
        )

        if days >= 14:
            members_14_plus += 1

        if days <= 7:
            bucket_index = 0
        elif days <= 14:
            bucket_index = 1
        elif days <= 21:
            bucket_index = 2
        else:
            bucket_index = 3

        buckets[bucket_index]["count"] += 1

    total = len(state.eligible_members)
    distribution = [
        {
            **bucket,
            "pct": (
                round(
                    bucket["count"] * 100 / total,
                    1,
                )
                if total
                else 0.0
            ),
        }
        for bucket in buckets
    ]

    return {
        "members_14_plus_days_without_visit": (
            members_14_plus
        ),
        "distribution": distribution,
    }



def _activation_metrics(
    state: _BaseHealthState,
    *,
    date_from: date,
    date_to: date,
) -> dict[str, Any]:
    buckets = [
        {
            "key": "SAME_DAY",
            "label": "Mismo día",
            "count": 0,
        },
        {
            "key": "DAYS_1_3",
            "label": "1–3 días",
            "count": 0,
        },
        {
            "key": "DAYS_4_7",
            "label": "4–7 días",
            "count": 0,
        },
        {
            "key": "DAYS_8_PLUS",
            "label": "8+ días",
            "count": 0,
        },
        {
            "key": "NO_FIRST_VISIT_RECORDED",
            "label": "7+ días sin primera visita",
            "count": 0,
        },
        {
            "key": "WITHIN_FIRST_7_DAYS",
            "label": "Alta reciente, aún sin visita",
            "count": 0,
        },
    ]

    new_members = [
        member
        for member in state.eligible_members.values()
        if (
            member.member_since is not None
            and date_from
            <= member.member_since
            <= date_to
        )
    ]

    for member in new_members:
        stats = state.member_visit_stats.get(
            member.id_socio
        )

        if stats is None:
            days_since_signup = (
                date_to - member.member_since
            ).days
            bucket_index = (
                5
                if days_since_signup < 7
                else 4
            )
            buckets[bucket_index]["count"] += 1
            continue

        days_to_first_visit = (
            stats.first_visit_date
            - member.member_since
        ).days

        if days_to_first_visit <= 0:
            bucket_index = 0
        elif days_to_first_visit <= 3:
            bucket_index = 1
        elif days_to_first_visit <= 7:
            bucket_index = 2
        else:
            bucket_index = 3

        buckets[bucket_index]["count"] += 1

    total = len(new_members)
    distribution = [
        {
            **bucket,
            "pct": (
                round(
                    bucket["count"] * 100 / total,
                    1,
                )
                if total
                else 0.0
            ),
        }
        for bucket in buckets
    ]

    return {
        "new_members": total,
        "distribution": distribution,
    }



def _follow_up_metrics(
    state: _BaseHealthState,
    *,
    date_from: date,
    date_to: date,
) -> dict[str, Any]:
    member_ids: set[str] = set()
    by_recency = 0
    by_low_frequency = 0

    for member in state.eligible_members.values():
        if not _member_is_active_on(
            member,
            date_to,
        ):
            continue

        last_visit = (
            state.last_known_visit_by_member.get(
                member.id_socio
            )
        )
        has_14_plus_days_without_visit = (
            last_visit is not None
            and (date_to - last_visit).days >= 14
        )

        frequency = _member_weekly_frequency(
            member,
            state.member_visit_stats.get(
                member.id_socio
            ),
            date_from=date_from,
            date_to=date_to,
        )
        has_low_frequency = frequency < 1

        if has_14_plus_days_without_visit:
            by_recency += 1
        if has_low_frequency:
            by_low_frequency += 1

        if (
            has_14_plus_days_without_visit
            or has_low_frequency
        ):
            member_ids.add(member.id_socio)

    return {
        "count": len(member_ids),
        "member_ids": frozenset(member_ids),
        "by_recency": by_recency,
        "by_low_frequency": by_low_frequency,
    }


def _member_is_active_on(
    member: _EligibleMember,
    target_date: date,
) -> bool:
    if member.expiration_date < target_date:
        return False
    if (
        member.member_since is not None
        and member.member_since > target_date
    ):
        return False
    return True



def _other_active_accesses_metrics(
    state: _BaseHealthState,
) -> dict[str, Any]:
    counts: dict[str, int] = {}

    for member in state.other_active_members.values():
        tariff = member.tariff or "Sin tarifa"
        counts[tariff] = counts.get(tariff, 0) + 1

    distribution = [
        {
            "tariff": tariff,
            "count": count,
        }
        for tariff, count in sorted(
            counts.items(),
            key=lambda item: (
                -item[1],
                item[0].casefold(),
            ),
        )
    ]

    return {
        "count": len(state.other_active_members),
        "tariff_distribution": distribution,
    }



def _positive_int(
    value: object,
    *,
    field_name: str,
    default: int,
) -> int:
    if value in (None, ""):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise SportsAnalysisValidationError(
            f"{field_name} inválido."
        ) from exc
    if parsed <= 0:
        raise SportsAnalysisValidationError(
            f"{field_name} inválido."
        )
    return parsed


def _row_value(
    row: Any,
    name: str,
    index: int,
) -> Any:
    mapping = getattr(
        row,
        "_mapping",
        None,
    )
    if mapping is not None and name in mapping:
        return mapping[name]

    try:
        return getattr(row, name)
    except (AttributeError, TypeError):
        pass

    try:
        return row[index]
    except (
        IndexError,
        KeyError,
        TypeError,
    ):
        return None


def _record_timing(
    timings: dict[str, float] | None,
    name: str,
    started: float,
) -> None:
    if timings is None:
        return

    timings[name] = round(
        (perf_counter() - started) * 1000,
        2,
    )


def _clean_text(value: Any) -> str | None:
    normalized = str(
        value or ""
    ).strip()
    return normalized or None
