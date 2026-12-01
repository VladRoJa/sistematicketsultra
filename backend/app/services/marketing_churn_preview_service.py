"""Read-only Warehouse adapter for monthly churn potential preview."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from app.extensions import db
from app.models.warehouse import (
    SociosActivosSnapshotORM, SociosActivosSnapshotRowORM,
    SociosVencidosSnapshotORM, SociosVencidosCarteraORM,
)
from app.services.marketing_churn_eligibility import (
    ChurnCandidate, evaluate_potential, normalize_member_id, UNCLASSIFIED,
    resolve_tariff_classification, tariff_classification_evidence,
)
from app.services.marketing_tariff_normalization import normalize_marketing_tariff_key
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_reactivation_candidate_query import (
    build_latest_operational_episode_query,
)
from app.warehouse.services.socios_vencidos_current_status_resolver import (
    normalize_socios_vencidos_branch_key,
    prepare_socios_vencidos_current_status_context,
    resolve_socios_vencidos_rows_with_context,
)


class ChurnPreviewError(RuntimeError):
    """The read-only preview cannot be computed with trustworthy source dates."""


def _exact_active_snapshot(session: Any, cutoff: date):
    snapshot = (
        session.query(SociosActivosSnapshotORM)
        .filter(
            SociosActivosSnapshotORM.report_type_key == "socios_activos",
            SociosActivosSnapshotORM.snapshot_kind == "daily",
            SociosActivosSnapshotORM.is_canonical.is_(True),
            SociosActivosSnapshotORM.cutoff_date == cutoff,
        )
        .order_by(
            SociosActivosSnapshotORM.captured_at.desc(),
            SociosActivosSnapshotORM.id.desc(),
        )
        .first()
    )
    if snapshot is None or snapshot.row_count_valid <= 0:
        raise ChurnPreviewError(f"Missing or empty canonical active snapshot: {cutoff}")
    return snapshot


def _coverage_ids(session: Any, start: date, end: date) -> list[int]:
    batches = (
        session.query(SociosVencidosSnapshotORM)
        .filter(
            SociosVencidosSnapshotORM.report_type_key == "socios_vencidos",
            SociosVencidosSnapshotORM.row_storage_mode == "CARTERA_ONLY",
            SociosVencidosSnapshotORM.date_from <= end,
            SociosVencidosSnapshotORM.date_to >= start,
            SociosVencidosSnapshotORM.date_to <= end,
        )
        .order_by(SociosVencidosSnapshotORM.date_from, SociosVencidosSnapshotORM.id)
        .all()
    )
    cursor = start
    ids = []
    for batch in batches:
        if batch.date_from > cursor:
            break
        if batch.date_to >= cursor:
            ids.append(int(batch.id))
            cursor = batch.date_to + timedelta(days=1)
        if cursor > end:
            return ids
    raise ChurnPreviewError(f"Expired-member source coverage gap starting {cursor}")


def evaluate_monthly_churn(
    *, business_date: date, date_to: date, session: Any | None = None,
    fresh_expired_snapshot_ids: list[int] | None = None,
) -> tuple[dict[str, Any], tuple[ChurnCandidate, ...]]:
    """No provider, writes, campaigns or production activation.

    The prior-month snapshot is the primary KPI reference. The same-day
    current snapshot fills absent tariffs and resolves active status. Coverage is preliminary; branch completeness and
    identity/consent require final validation before the later dispatch stage.
    """
    start = business_date.replace(day=1)
    if not start <= date_to <= business_date:
        raise ChurnPreviewError("date_to must be within the current business month")
    active_session = db.session if session is None else session
    reference = _exact_active_snapshot(active_session, start - timedelta(days=1))
    current = _exact_active_snapshot(active_session, business_date)
    if fresh_expired_snapshot_ids is None:
        coverage_ids = _coverage_ids(active_session, start, date_to)
    else:
        # The operational gate already checked freshness and current observations.
        # Also verify exact contiguous source identity at this read boundary.
        from app.services.marketing_churn_operational_gates import monthly_expired_windows
        batches = active_session.query(SociosVencidosSnapshotORM).filter(
            SociosVencidosSnapshotORM.id.in_(fresh_expired_snapshot_ids),
            SociosVencidosSnapshotORM.report_type_key == "socios_vencidos",
            SociosVencidosSnapshotORM.row_storage_mode == "CARTERA_ONLY",
        ).order_by(SociosVencidosSnapshotORM.date_from).all()
        if ([int(batch.id) for batch in batches] != fresh_expired_snapshot_ids
                or [(b.date_from, b.date_to) for b in batches] != list(monthly_expired_windows(date_to))):
            raise ChurnPreviewError("Invalid fresh expired source coverage")
        coverage_ids = list(fresh_expired_snapshot_ids)
    prior_rows = active_session.query(
        SociosActivosSnapshotRowORM.tarifa, SociosActivosSnapshotRowORM.aplica_kpi,
    ).filter(SociosActivosSnapshotRowORM.snapshot_id == reference.id).all()
    if len(prior_rows) != reference.row_count_valid:
        raise ChurnPreviewError("KPI reference row count does not match metadata")
    branch_rows = active_session.query(
        SociosActivosSnapshotRowORM.sucursal_raw,
        SociosActivosSnapshotRowORM.id_socio,
        SociosActivosSnapshotRowORM.tarifa,
        SociosActivosSnapshotRowORM.aplica_kpi,
    ).filter(SociosActivosSnapshotRowORM.snapshot_id == current.id).all()
    if len(branch_rows) != current.row_count_valid:
        raise ChurnPreviewError("Current active row count does not match metadata")
    covered_branches = {
        normalize_socios_vencidos_branch_key(row[0]) for row in branch_rows
    }
    active_member_ids = {
        member_id for row in branch_rows
        if (member_id := normalize_member_id(row[1])) is not None
    }
    if any(normalize_member_id(row[1]) is None for row in branch_rows):
        raise ChurnPreviewError("Current active snapshot has invalid member identity")
    fallback_allowed = reference.row_count_rejected == 0 and current.row_count_rejected == 0
    tariff_status, provenance = resolve_tariff_classification(
        prior_rows, ((row[2], row[3]) for row in branch_rows),
        fallback_allowed=fallback_allowed,
    )
    evidence = tariff_classification_evidence(
        tariff_status, provenance, fallback_allowed=fallback_allowed,
    )
    query = build_latest_operational_episode_query(
        session=active_session, date_from=start, date_to=date_to,
    )
    if fresh_expired_snapshot_ids is not None:
        query = query.filter(SociosVencidosCarteraORM.last_source_snapshot_id.in_(fresh_expired_snapshot_ids))
    rows = query.all()
    context = prepare_socios_vencidos_current_status_context(
        minimum_cutoff_date=date_to, activos_snapshot_id=int(current.id),
        session=active_session,
    )
    status = resolve_socios_vencidos_rows_with_context(
        vencidos_rows=rows, context=context, session=active_session,
    )
    result, candidates = evaluate_potential(
        rows, tariff_status=tariff_status,
        current_status={row.vencido_row_id: row.status for row in status},
        covered_branches=covered_branches,
        active_member_ids=active_member_ids,
        blacklisted_phones=get_blacklisted_phones(
            phones=[row.telefono_digits for row in rows], session=active_session,
        ),
    )
    # Counts by source and KPI decision, before other eligibility filters.
    classified_episodes = defaultdict(Counter)
    for row in rows:
        key = normalize_marketing_tariff_key(row.tarifa)
        classified_episodes[provenance.get(key, "UNCLASSIFIED")][
            tariff_status.get(key, UNCLASSIFIED)
        ] += 1
    result["kpi_episodes_by_source"] = {
        source: dict(sorted(counts.items()))
        for source, counts in sorted(classified_episodes.items())
    }
    result["sources"] = {
        "business_date": business_date.isoformat(),
        "date_from": start.isoformat(),
        "date_to": date_to.isoformat(),
        "kpi_snapshot_id": int(reference.id),
        "kpi_cutoff_date": reference.cutoff_date.isoformat(),
        "kpi_classification": evidence,
        "current_active_snapshot_id": int(current.id),
        "current_active_cutoff_date": current.cutoff_date.isoformat(),
        "coverage_snapshot_ids": coverage_ids,
        **({"fresh_expired_snapshot_ids": list(fresh_expired_snapshot_ids)} if fresh_expired_snapshot_ids is not None else {}),
        "coverage_scope": "DATE_RANGES_ONLY_NOT_BRANCH_COMPLETENESS",
    }
    return result, candidates


def preview_monthly_churn(*, business_date: date, date_to: date, session: Any | None = None,
                          fresh_expired_snapshot_ids: list[int] | None = None) -> dict[str, Any]:
    result, _ = evaluate_monthly_churn(business_date=business_date, date_to=date_to, session=session,
                                      fresh_expired_snapshot_ids=fresh_expired_snapshot_ids)
    return result
