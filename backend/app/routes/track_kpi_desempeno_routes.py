from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from app.routes.track_routes import _require_track_read_role
from app.warehouse.services.kpi_desempeno_query_service import (
    KpiDesempenoQueryServiceError,
    build_historical_branch_series_section,
    build_historical_closing_section,
    build_monthly_closing_section,
    build_monthly_branch_year_overlay_section,
    build_weekly_closing_section,
    build_weekly_branch_series_section,
)


track_kpi_desempeno_bp = Blueprint(
    "track_kpi_desempeno_bp",
    __name__,
)


def _get_default_target_month() -> str:
    today = datetime.now(ZoneInfo("America/Tijuana")).date()
    return f"{today.year:04d}-{today.month:02d}"


@track_kpi_desempeno_bp.route("/monthly-report", methods=["GET"])
@jwt_required()
def get_kpi_desempeno_monthly_report_endpoint():
    """
    Endpoint KPI Desempeño Fase 1.

    Fase 1:
    - cierre semanal de socios
    - cierre mensual de socios
    - histórico desde 2023 con granularidad controlada
    """
    try:
        _require_track_read_role()
        from app.warehouse.services.track_equivalent_config_service import enabled
        from app.warehouse.services.track_equivalent_access_service import current_track_user, authorized_catalog
        metric = request.args.get("socios_metric", "totales" if enabled() else "ultra")
        if metric not in {"ultra", "agregadoras", "totales"}:
            raise KpiDesempenoQueryServiceError("Modalidad de socios inválida.")
        if metric != "ultra" and not enabled():
            return jsonify(status="error", message="Funcionalidad desactivada."), 404
        overlay_options = {}
        if enabled():
            overlay_options = dict(metric=metric, authorized_branches=authorized_catalog(current_track_user()))

        target_month = (
            request.args.get("target_month")
            or _get_default_target_month()
        )
        start_month = request.args.get("start_month") or "2023-01"
        history_granularity = (
            request.args.get("history_granularity")
            or "quarterly"
        )

        preload = enabled() and request.args.get("preload_socios") == "true"
        capacity_options = {"capacity_cache": {}} if preload else {}
        weekly_branch_series_section = build_weekly_branch_series_section(
            **capacity_options,
            start_month=start_month,
            end_month=target_month,
        )

        historical_branch_series_section = build_historical_branch_series_section(
            **capacity_options,
            start_month=start_month,
            end_month=target_month,
            granularity=history_granularity,
        )

        current_date = (datetime.now(ZoneInfo("America/Tijuana")).date()
                        if request.args.get("include_current_month") == "true" else None)
        overlays = None
        if preload:
            from app.warehouse.services.track_equivalent_history_service import build_equivalent_overlay_bundle
            branches = overlay_options["authorized_branches"]
            ultra = build_monthly_branch_year_overlay_section(start_year=2023, end_month=target_month,
                current_business_date=current_date, authorized_branches=branches)
            overlays = build_equivalent_overlay_bundle(end_month=target_month, current_business_date=current_date,
                branches=branches, ultra=ultra)
            monthly_branch_year_overlay_section = overlays[metric]
        else:
            monthly_branch_year_overlay_section = build_monthly_branch_year_overlay_section(
                **overlay_options, start_year=2023, end_month=target_month, current_business_date=current_date)

        weekly_closing_section = build_weekly_closing_section(
            target_month=target_month,
        )

        monthly_closing_section = build_monthly_closing_section(
            target_month=target_month,
        )

        historical_closing_section = build_historical_closing_section(
            start_month=start_month,
            end_month=target_month,
            granularity=history_granularity,
        )

        response: dict[str, Any] = {
            "status": "ok",
            "module": "kpi_desempeno",
            "phase": "fase_1",
            "metadata": {
                "source": "warehouse",
                "report_type_key": "kpi_desempeno",
                "snapshot_kind": "daily",
                "canonical_only": True,
                "target_month": target_month,
                "start_month": start_month,
                "history_granularity": history_granularity,
                "timezone": "America/Tijuana",
                "permissions_mode": "track_read",
            },
            "sections": [
                weekly_branch_series_section,
                historical_branch_series_section,
                monthly_branch_year_overlay_section,
                weekly_closing_section,
                monthly_closing_section,
                historical_closing_section,
            ],
        }

        if overlays is not None:
            response["monthly_branch_year_overlays"] = overlays
        return jsonify(response), 200

    except PermissionError as exc:
        return jsonify(
            {
                "status": "error",
                "message": str(exc),
            }
        ), 403

    except KpiDesempenoQueryServiceError as exc:
        return jsonify(
            {
                "status": "error",
                "message": str(exc),
            }
        ), 400

    except Exception as exc:
        return jsonify(
            {
                "status": "error",
                "message": "Falló la consulta de KPI Desempeño.",
                "detail": str(exc),
            }
        ), 500




