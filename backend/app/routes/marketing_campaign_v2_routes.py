from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
import json
from typing import Any

from flask import Blueprint, current_app, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models.user_model import UserORM
from app.models.warehouse import TrackBranchCatalogORM
from app.services.marketing_access import (
    MarketingAuthorizationError,
    resolve_marketing_access,
)
from app.services.marketing_branch_scope import marketing_branch_keys_by_sucursal_ids
from app.services import marketing_campaign_v2_audience_service as audience
from app.services import marketing_campaign_v2_tariff_classifier_service as tariff_classifier
from app.services.marketing_campaign_v2_creation_service import (
    MarketingCampaignV2CreationValidationError,
    MarketingCampaignV2EmptyAudienceError,
    MarketingCampaignV2PersistenceError,
    MarketingCampaignV2PreviewMismatchError,
    build_campaign_v2_freeze_preview,
    freeze_campaign_v2,
)
from app.services.marketing_campaign_v2_excel_import_service import (
    ExcelCampaignImportValidationError,
    ExcelCampaignImportConflictError,
    preview_excel_campaign,
    freeze_excel_campaign,
)
from app.services.marketing_campaign_v2_cobranza_send_service import (
    CobranzaSendConflict, enqueue_cobranza_send,
)
from app.services.marketing_campaign_v2_blacklist_service import (
    XLSX_MIMETYPE as BLACKLIST_XLSX_MIMETYPE,
    MarketingCampaignV2BlacklistPersistenceError,
    MarketingCampaignV2BlacklistValidationError,
    export_campaign_v2_blacklist_xlsx,
    get_campaign_v2_blacklist_summary,
    import_campaign_v2_blacklist_xlsx,
)
from app.services.marketing_campaign_v2_delivery_export_service import (
    campaign_v2_delivery_export_mimetype,
    export_campaign_v2_delivery_package,
    export_campaign_v2_sendable_package,
)
from app.services.marketing_campaign_v2_dispatch_config_service import (
    DEFAULT_PROVIDER as CAMPAIGN_V2_DISPATCH_PROVIDER,
    MarketingCampaignV2DispatchConfigConflictError,
    MarketingCampaignV2DispatchConfigError,
    MarketingCampaignV2DispatchConfigNotFoundError,
    MarketingCampaignV2DispatchConfigValidationError,
    list_channel_bindings,
    list_templates,
    save_channel_binding,
    save_template,
)
from app.services.marketing_campaign_v2_qa_manual_service import (
    MarketingCampaignV2QAManualValidationError,
    MarketingCampaignV2QAManualConflictError,
    MarketingCampaignV2QAManualPersistenceError,
)
from app.services.marketing_campaign_v2_qa_http_service import (
    preview_qa_manual_http,
    freeze_qa_manual_http,
)
from app.services.marketing_campaign_v2_portfolio_review_service import (
    list_portfolio_review,
)
from app.services.marketing_campaign_v2_channel_portfolio_evidence_service import (
    CampaignV2ChannelPortfolioValidationError,
    CampaignV2ChannelPortfolioConflictError,
    list_channel_portfolio_evidence,
    register_channel_portfolio_evidence,
)
from app.services.marketing_campaign_v2_portfolio_reference_service import (
    CampaignV2PortfolioReferenceValidationError,
    CampaignV2PortfolioReferenceConflictError,
    list_portfolio_references,
    register_portfolio_reference,
)
from app.services.marketing_campaign_v2_quota_service import (
    CampaignV2QuotaValidationError,
    CampaignV2QuotaConflictError,
    list_quota_evidence,
    register_quota_policy,
    register_quota_capacity,
    assess_preflight_capacity,
)
from app.services.marketing_campaign_v2_failed_cohort_service import (
    FailedCohortConflict, FailedCohortNotFound, FailedCohortValidation,
    preview_failed_cohort, freeze_failed_cohort,
)
from app.services.marketing_campaign_v2_held_derived_cohort_service import (
    freeze_derived_held_cohort,
)
from app.services.marketing_campaign_v2_held_release_intent_service import (
    HeldReleaseConflict,
    HeldReleaseNotFound,
    HeldReleaseValidation,
    preview_held_release,
    request_held_release_intent,
)
from app.services.marketing_campaign_v2_governed_reconciliation_service import (
    GovernedReconciliationConflict,
    GovernedReconciliationValidation,
    escalate_stale_governed_claim,
    record_governed_provider_resolution,
)
from app.services.marketing_campaign_v2_governed_monitor_service import (
    GovernedMonitorNotFound,
    GovernedMonitorValidation,
    read_governed_dispatch_monitor,
)
from app.services.marketing_campaign_v2_background_job_service import (
    BackgroundJobConflict, BackgroundJobDisabled, BackgroundJobNotFound,
    BackgroundJobValidation, enqueue_background_job, get_background_job,
    list_background_jobs, stop_background_job, resolve_unattempted_review,
)

from app.services.marketing_campaign_v2_governed_dispatch_service import (
    GovernedDispatchConflict,
    GovernedDispatchDisabled,
    authorize_governed_dispatch,
    execute_governed_child,
    review_execution,
)
from app.services.marketing_campaign_v2_manifest_service import (
    materialize_approved_manifest,
)
from app.services.marketing_campaign_v2_reauthorization_service import (
    CampaignV2ReauthorizationError, reauthorize_unattempted_dispatch,
)
from app.services.marketing_campaign_v2_dispatch_approval_service import (
    CampaignV2ApprovalValidationError,
    CampaignV2ApprovalConflictError,
    approve_dispatch_reservation,
    get_dispatch_approval,
)
from app.services.marketing_campaign_v2_usd_pricing_service import estimate_automatic_usd_maximum
from app.services.marketing_campaign_v2_budget_service import (
    CampaignV2BudgetValidationError,
    CampaignV2BudgetConflictError,
    estimate_preflight_cost,
    list_cost_rate_revisions,
    register_cost_rate_revision,
)
from app.services.marketing_campaign_v2_preparation_service import (
    ValidationError as CampaignV2PreparationValidationError,
    review_ambiguous_branches,
    apply_ambiguous_branch_exclusions,
    review_previous_contacts,
    apply_previous_contacts,
)
from app.services.marketing_contract_pause_gate import ContractPauseBlocked
from app.services.marketing_contract_pause_shared import pause_block_message
from app.services.marketing_campaign_v2_preflight_service import (
    CampaignV2PreflightPlan,
    build_campaign_v2_preflight,
    serialize_campaign_v2_preflight,
)
from app.services.marketing_campaign_v2_template_evidence_service import (
    TemplateEvidenceValidation, register_template_evidence,
)
from app.services.marketing_campaign_v2_template_upload_service import (
    MAX_IMAGE_BYTES,
    TemplateUploadError,
    create_upload,
    serialize_upload,
    template_upload_enabled,
    upload_history,
    upload_targets,
)
from app.services.marketing_campaign_v2_provider import (
    CampaignProviderConfigurationError,
)
from app.services.marketing_campaign_v2_schedule_service import (
    MarketingCampaignV2ScheduleValidationError,
)
from app.services.marketing_campaign_v2_reconciliation_service import (
    MarketingCampaignV2ReconciliationConflictError,
    MarketingCampaignV2ReconciliationNotFoundError,
    MarketingCampaignV2ReconciliationPersistenceError,
    MarketingCampaignV2ReconciliationValidationError,
    reconcile_campaign_v2_provider_child,
)
from app.services.marketing_campaign_v2_retry_service import (
    MarketingCampaignV2SafeRetryConflictError,
    MarketingCampaignV2SafeRetryDisabledError,
    MarketingCampaignV2SafeRetryNotFoundError,
    MarketingCampaignV2SafeRetryPersistenceError,
    MarketingCampaignV2SafeRetryPreconditionError,
    MarketingCampaignV2SafeRetryValidationError,
    retry_campaign_v2_provider_child,
)
from app.services.marketing_campaign_v2_submit_service import (
    MarketingCampaignV2SubmitConflictError,
    MarketingCampaignV2SubmitDisabledError,
    MarketingCampaignV2SubmitPersistenceError,
    MarketingCampaignV2SubmitPreconditionError,
    MarketingCampaignV2SubmitValidationError,
    get_campaign_v2_submit_state,
    serialize_campaign_v2_submit_result,
    submit_campaign_v2,
)
from app.integrations.iventas.broadcast_provider import (
    IVentasBroadcastProvider,
)
from app.services.marketing_campaign_v2_query_service import (
    CAMPAIGN_V2_PURPOSES,
    MarketingCampaignV2NotFoundError,
    MarketingCampaignV2QueryValidationError,
    get_campaign_v2,
    get_campaign_v2_recipient,
    list_campaign_v2,
    list_campaign_v2_recipients,
    update_campaign_v2_purpose,
)
from app.services.marketing_campaign_v2_provider_binding_service import (
    MarketingCampaignV2ProviderBindingConflictError,
    MarketingCampaignV2ProviderBindingPersistenceError,
    MarketingCampaignV2ProviderBindingValidationError,
    bind_campaign_v2_provider,
)
from app.services.marketing_campaign_v2_provider_stats_service import (
    MarketingCampaignV2ProviderStatsUnboundError,
    MarketingCampaignV2ProviderStatsUnsupportedError,
    MarketingCampaignV2ProviderStatsUpstreamError,
    get_campaign_v2_provider_stats,
)
from app.services.marketing_campaign_v2_followup_freeze_service import (
    FollowupFreezeValidationError,
    FollowupFreezeConflictError,
    freeze_followup_campaign,
)
from app.services.marketing_campaign_v2_followup_preview_service import (
    FollowupPreviewValidationError,
    FollowupPreviewConflictError,
    FollowupPreviewUnavailableError,
    build_followup_preview,
)
from app.services.marketing_campaign_v2_provider_stats_snapshot_service import (
    MarketingCampaignV2ProviderStatsSnapshotPersistenceError,
    capture_campaign_v2_provider_stats_snapshot,
    get_latest_campaign_v2_provider_stats_snapshot,
    list_campaign_v2_provider_stats_snapshots,
)
from app.services.marketing_campaign_v2_provider_history_service import (
    MarketingCampaignV2ProviderHistoryValidationError,
    get_provider_history_for_phones,
)
from app.services.marketing_campaign_v2_reporting_service import (
    MarketingCampaignV2ReportingValidationError,
    build_campaign_v2_consolidated_report,
    build_campaign_v2_individual_report,
    build_campaign_v2_reporting_export_dataset,
    build_campaign_v2_commercial_attribution,
    build_campaign_v2_commercial_attribution_batch,
)
from app.services.marketing_campaign_v2_reporting_excel_service import (
    XLSX_MIMETYPE,
    build_campaign_v2_reporting_excel,
)
from app.services.marketing_campaign_v2_performance_service import (
    CampaignV2PerformanceValidationError,
    build_campaign_v2_performance,
)


marketing_campaign_v2_bp = Blueprint("marketing_campaign_v2", __name__)


class MarketingCampaignV2RouteValidationError(ValueError):
    pass


@marketing_campaign_v2_bp.get("/campaigns-v2/commercial-tariffs")
@jwt_required()
def campaign_v2_commercial_tariffs_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _campaign_v2_allowed_sucursal_keys(access)
        return jsonify({"tariffs": audience.commercial_tariff_options(session=db.session)})
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló la consulta del catálogo comercial.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/options")
@jwt_required()
def campaign_v2_options_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        allowed = _campaign_v2_allowed_sucursal_keys(access)
        branch_options = _campaign_v2_branch_options(allowed)
        return jsonify(
            {
                "sources": [
                    audience.SOURCE_EXPIRED_MEMBERS,
                    audience.SOURCE_ACTIVE_MEMBERS,
                    audience.SOURCE_FUNNEL_PORTFOLIO,
                ],
                "source_filters": {
                    audience.SOURCE_FUNNEL_PORTFOLIO: {
                        "required": [
                            "funnel_month",
                            "funnel_cutoff_date",
                        ],
                        "not_applicable": [
                            "audience_families",
                            "expiration_date_from",
                            "expiration_date_to",
                            "adeudo_min",
                            "adeudo_max",
                            "tarifa",
                            "categoria_tarifa",
                        ],
                        "cutoff_policy": "EXACT_COMPLETE",
                    }
                },
                "selectable_audience_families": list(
                    audience.SELECTABLE_AUDIENCE_FAMILIES
                ),
                "commercial_segments": {
                    "memberships": [{"key": key, "label": label} for key, label in audience.COMMERCIAL_MEMBERSHIP_SEGMENTS.items()],
                    "special": [{"key": key, "label": label} for key, label in audience.COMMERCIAL_SPECIAL_SEGMENTS.items()],
                },
                "non_selectable_classifications": [
                    "MES",
                    "OUT_OF_SEGMENT",
                    "UNCLASSIFIED",
                ],
                "purposes": list(CAMPAIGN_V2_PURPOSES),
                "iventas_current_statuses": list(
                    audience.IVENTAS_CURRENT_STATUSES
                ),
                "historical_targeting": {
                    "modes": list(audience.HISTORICAL_TARGETING_MODES),
                    "matches": list(audience.HISTORICAL_TARGETING_MATCHES),
                    "delivery_buckets": list(
                        audience.HISTORICAL_TARGETING_DELIVERY_BUCKETS
                    ),
                    "outcomes": list(audience.HISTORICAL_TARGETING_OUTCOMES),
                    "button_interaction": True,
                    "window_modes": list(
                        audience.HISTORICAL_TARGETING_WINDOW_MODES
                    ),
                    "legacy_history_exclusion_supported": True,
                },
                "tariff_categories": list(
                    tariff_classifier.list_canonical_tariff_categories(
                        session=db.session,
                    )
                ),
                "branch_options": branch_options,
                "scope": {
                    "is_global": bool(access.is_global),
                    "can_manage_dispatch_config": bool(
                        access.is_global and getattr(access, "can_manage_dispatch_config", False)
                    ),
                    "allowed_sucursal_keys": (
                        list(allowed) if allowed is not None else None
                    ),
                },
            }
        ), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló la consulta de opciones de Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/blacklist")
@jwt_required()
def campaign_v2_blacklist_summary_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _require_campaign_v2_global_management(access)
        return jsonify(
            get_campaign_v2_blacklist_summary(session=db.session)
        ), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló la consulta de lista negra Campaign V2.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/blacklist/import")
@jwt_required()
def campaign_v2_blacklist_import_endpoint():
    try:
        user, access = _resolve_campaign_v2_request()
        _require_campaign_v2_global_management(access)
        upload = request.files.get("file")
        if upload is None:
            raise MarketingCampaignV2BlacklistValidationError(
                "Debes seleccionar un archivo .xlsx."
            )
        result = import_campaign_v2_blacklist_xlsx(
            file_bytes=upload.read(),
            filename=upload.filename or "",
            created_by_user_id=int(user.id),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2BlacklistValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2BlacklistPersistenceError:
        return _error("No fue posible guardar la lista negra Campaign V2.", 500)
    except Exception:
        return _error("Falló la importación de lista negra Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/blacklist/export")
@jwt_required()
def campaign_v2_blacklist_export_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _require_campaign_v2_global_management(access)
        payload, filename = export_campaign_v2_blacklist_xlsx(
            session=db.session,
        )
        return send_file(
            BytesIO(payload),
            mimetype=BLACKLIST_XLSX_MIMETYPE,
            as_attachment=True,
            download_name=filename,
            max_age=0,
        )
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló la exportación de lista negra Campaign V2.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/excel/preview")
@jwt_required()
def campaign_v2_excel_preview_endpoint():
    """Parse an uploaded file and compute a read-only audience fingerprint."""
    try:
        _, access = _resolve_campaign_v2_request()
        if set(request.form) != {"name", "purpose", "template_id"} or set(request.files) != {"file"}:
            raise ExcelCampaignImportValidationError(
                "Requiere name, purpose, template_id y un archivo Excel/CSV."
            )
        upload = request.files["file"]
        result = preview_excel_campaign(
            file_bytes=upload.read(), filename=upload.filename or "",
            name=request.form["name"], purpose=request.form["purpose"],
            template_id=_parse_positive_query_int(request.form["template_id"], field_name="template_id"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (ExcelCampaignImportValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except ContractPauseBlocked as exc:
        return _error(pause_block_message(exc), 409)
    except Exception:
        current_app.logger.exception("Campaign V2 Excel preview failed")
        return _error("Falló la validación del Excel de campaña.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/excel/freeze")
@jwt_required()
def campaign_v2_excel_freeze_endpoint():
    """Immutable freeze; never contacts iVentas or submits a provider campaign."""
    try:
        user, access = _resolve_campaign_v2_request()
        fields = {"name", "purpose", "template_id", "expected_preview_fingerprint"}
        if set(request.form) != fields or set(request.files) != {"file"}:
            raise ExcelCampaignImportValidationError(
                "Requiere name, purpose, template_id, fingerprint y archivo."
            )
        upload = request.files["file"]
        result = freeze_excel_campaign(
            file_bytes=upload.read(), filename=upload.filename or "",
            name=request.form["name"], purpose=request.form["purpose"],
            template_id=_parse_positive_query_int(request.form["template_id"], field_name="template_id"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            expected_preview_fingerprint=request.form["expected_preview_fingerprint"],
            created_by_user_id=int(user.id),
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (ExcelCampaignImportValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except ExcelCampaignImportConflictError as exc:
        return _error(str(exc), 409)
    except ContractPauseBlocked as exc:
        return _error(pause_block_message(exc), 409)
    except Exception:
        current_app.logger.exception("Campaign V2 Excel freeze failed")
        return _error("No fue posible congelar el Excel de campaña.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/preview")
@jwt_required()
def campaign_v2_preview_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        payload = _parse_payload(
            {
                "source",
                "audience_families",
                "commercial_segments",
                "tariff_keys",
                "expiration_date_from",
                "expiration_date_to",
                "adeudo_min",
                "adeudo_max",
                "selected_sucursal_keys",
                "excluded_sucursal_keys",
                "history_exclusion",
                "historical_targeting",
                "iventas_current_statuses",
                "funnel_month",
                "funnel_cutoff_date",
            }
        )
        _reject_ambiguous_history_payload(payload)
        result = build_campaign_v2_freeze_preview(
            source=payload.get("source"),
            audience_families=payload.get("audience_families"),
            commercial_segments=payload.get("commercial_segments"),
            tariff_keys=payload.get("tariff_keys"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            expiration_date_from=payload.get("expiration_date_from"),
            expiration_date_to=payload.get("expiration_date_to"),
            adeudo_min=payload.get("adeudo_min"),
            adeudo_max=payload.get("adeudo_max"),
            selected_sucursal_keys=payload.get("selected_sucursal_keys"),
            excluded_sucursal_keys=payload.get("excluded_sucursal_keys"),
            history_exclusion=payload.get("history_exclusion"),
            historical_targeting=payload.get("historical_targeting"),
            iventas_current_statuses=payload.get("iventas_current_statuses"),
            funnel_month=payload.get("funnel_month"),
            funnel_cutoff_date=payload.get("funnel_cutoff_date"),
            marketing_access=access,
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2CreationValidationError) as exc:
        return _error(str(exc), 400)
    except ContractPauseBlocked as exc:
        return _error(pause_block_message(exc), 409)
    except Exception:
        return _error("Falló el Preview de Campaign V2.", 500)

@marketing_campaign_v2_bp.post("/campaigns-v2/preview-detail")
@jwt_required()
def campaign_v2_preview_detail_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        payload = _parse_payload(
            {
                "source",
                "audience_families",
                "commercial_segments",
                "tariff_keys",
                "expiration_date_from",
                "expiration_date_to",
                "adeudo_min",
                "adeudo_max",
                "selected_sucursal_keys",
                "excluded_sucursal_keys",
                "bucket",
                "audience_family",
                "page",
                "page_size",
                "history_exclusion",
                "historical_targeting",
                "iventas_current_statuses",
                "funnel_month",
                "funnel_cutoff_date",
            }
        )
        _reject_ambiguous_history_payload(payload)
        result = audience.build_campaign_v2_audience_preview_detail(
            source=payload.get("source"),
            audience_families=payload.get("audience_families"),
            commercial_segments=payload.get("commercial_segments"),
            tariff_keys=payload.get("tariff_keys"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            bucket=payload.get("bucket"),
            audience_family=payload.get("audience_family"),
            page=payload.get("page", 1),
            page_size=payload.get("page_size", 50),
            expiration_date_from=payload.get("expiration_date_from"),
            expiration_date_to=payload.get("expiration_date_to"),
            adeudo_min=payload.get("adeudo_min"),
            adeudo_max=payload.get("adeudo_max"),
            selected_sucursal_keys=payload.get("selected_sucursal_keys"),
            excluded_sucursal_keys=payload.get("excluded_sucursal_keys"),
            history_exclusion=payload.get("history_exclusion"),
            historical_targeting=payload.get("historical_targeting"),
            iventas_current_statuses=payload.get("iventas_current_statuses"),
            funnel_month=payload.get("funnel_month"),
            funnel_cutoff_date=payload.get("funnel_cutoff_date"),
            marketing_access=access,
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, audience.MarketingCampaignV2AudienceValidationError) as exc:
        return _error(str(exc), 400)
    except ContractPauseBlocked as exc:
        return _error(pause_block_message(exc), 409)
    except RuntimeError:
        return _error("El detalle ya no coincide con el Preview de Campaign V2.", 409)
    except Exception:
        return _error("Falló el detalle del Preview de Campaign V2.", 500)

@marketing_campaign_v2_bp.post("/campaigns-v2")
@jwt_required()
def freeze_campaign_v2_endpoint():
    try:
        user, access = _resolve_campaign_v2_request()
        payload = _parse_payload(
            {
                "name",
                "purpose",
                "source",
                "audience_families",
                "commercial_segments",
                "tariff_keys",
                "expiration_date_from",
                "expiration_date_to",
                "adeudo_min",
                "adeudo_max",
                "selected_sucursal_keys",
                "excluded_sucursal_keys",
                "history_exclusion",
                "historical_targeting",
                "iventas_current_statuses",
                "funnel_month",
                "funnel_cutoff_date",
                "expected_preview_fingerprint",
            }
        )
        _reject_ambiguous_history_payload(payload)
        result = freeze_campaign_v2(
            name=payload.get("name"),
            purpose=payload.get("purpose"),
            source=payload.get("source"),
            audience_families=payload.get("audience_families"),
            commercial_segments=payload.get("commercial_segments"),
            tariff_keys=payload.get("tariff_keys"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            expected_preview_fingerprint=payload.get("expected_preview_fingerprint"),
            created_by_user_id=int(user.id),
            expiration_date_from=payload.get("expiration_date_from"),
            expiration_date_to=payload.get("expiration_date_to"),
            adeudo_min=payload.get("adeudo_min"),
            adeudo_max=payload.get("adeudo_max"),
            selected_sucursal_keys=payload.get("selected_sucursal_keys"),
            excluded_sucursal_keys=payload.get("excluded_sucursal_keys"),
            history_exclusion=payload.get("history_exclusion"),
            historical_targeting=payload.get("historical_targeting"),
            iventas_current_statuses=payload.get("iventas_current_statuses"),
            funnel_month=payload.get("funnel_month"),
            funnel_cutoff_date=payload.get("funnel_cutoff_date"),
            marketing_access=access,
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2CreationValidationError) as exc:
        return _error(str(exc), 400)
    except (MarketingCampaignV2PreviewMismatchError, MarketingCampaignV2EmptyAudienceError) as exc:
        return _error(str(exc), 409)
    except ContractPauseBlocked as exc:
        return _error(pause_block_message(exc), 409)
    except MarketingCampaignV2PersistenceError:
        return _error("No fue posible congelar Campaign V2.", 500)
    except Exception:
        return _error("Falló la creación de Campaign V2.", 500)

@marketing_campaign_v2_bp.get("/campaigns-v2/tariffs/unclassified")
@jwt_required()
def list_campaign_v2_unclassified_tariffs_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(
            {
                "source",
                "expiration_date_from",
                "expiration_date_to",
            }
        )
        result = tariff_classifier.list_unclassified_tariffs(
            source=request.args.get("source"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            expiration_date_from=request.args.get("expiration_date_from"),
            expiration_date_to=request.args.get("expiration_date_to"),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (
        MarketingCampaignV2RouteValidationError,
        audience.MarketingCampaignV2AudienceValidationError,
        tariff_classifier.MarketingCampaignV2TariffClassifierValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de tarifas sin clasificación.", 500)


@marketing_campaign_v2_bp.put(
    "/campaigns-v2/tariffs/<path:tarifa_key>/classification"
)
@jwt_required()
def classify_campaign_v2_tariff_endpoint(tarifa_key: str):
    try:
        user, access = _resolve_campaign_v2_request()
        _validate_query_args(
            {
                "source",
                "expiration_date_from",
                "expiration_date_to",
            }
        )
        payload = _parse_payload({"categoria_tarifa", "audience_family"})
        source = request.args.get("source")
        date_from = request.args.get("expiration_date_from")
        date_to = request.args.get("expiration_date_to")
        if source is None and (date_from is not None or date_to is not None):
            raise MarketingCampaignV2RouteValidationError(
                "source es obligatorio cuando se envía rango de vencimiento."
            )

        representative_raw = None
        if source is not None:
            representative_raw = tariff_classifier.stable_representative_for_key(
                tarifa_key=tarifa_key,
                source=source,
                allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
                expiration_date_from=date_from,
                expiration_date_to=date_to,
                session=db.session,
            )

        result = tariff_classifier.upsert_tariff_classification(
            tarifa_key=tarifa_key,
            categoria_tarifa=payload.get("categoria_tarifa"),
            audience_family=payload.get("audience_family"),
            user_id=int(user.id),
            representative_raw=representative_raw,
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (
        MarketingCampaignV2RouteValidationError,
        audience.MarketingCampaignV2AudienceValidationError,
        tariff_classifier.MarketingCampaignV2TariffClassifierValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except tariff_classifier.MarketingCampaignV2TariffClassifierPersistenceError:
        return _error("No fue posible guardar la clasificación de tarifa.", 500)
    except Exception:
        return _error("Falló la clasificación de tarifa Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2")
@jwt_required()
def list_campaign_v2_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args({"page", "page_size", "purpose", "source", "include_qa"})
        result = list_campaign_v2(
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            page=request.args.get("page", 1),
            page_size=request.args.get("page_size", 50),
            purpose=request.args.get("purpose"),
            source=request.args.get("source"),
            include_qa=request.args.get("include_qa", "true"),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QueryValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de Campaign V2.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/commercial-attribution/summary"
)
@jwt_required()
def campaign_v2_commercial_attribution_summary_endpoint():
    """Batch read for the visible saved-campaign page, without dispatch side effects."""
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        payload = _parse_payload({"campaign_ids"})
        result = build_campaign_v2_commercial_attribution_batch(
            campaign_ids=payload.get("campaign_ids"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Una o más campañas no están disponibles.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
        MarketingCampaignV2ReportingValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        current_app.logger.exception("Error en resumen comercial Campaign V2")
        return _error("Falló el resumen de atribución comercial.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/provider-history/lookup"
)
@jwt_required()
def lookup_campaign_v2_provider_history_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        payload = _parse_payload({"phones", "observed_before"})
        observed_before = _parse_optional_iso_datetime(
            payload.get("observed_before")
        )
        result = get_provider_history_for_phones(
            phones=payload.get("phones"),
            observed_before=observed_before,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2ProviderHistoryValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error(
            "Falló la consulta histórica provider de Campaign V2.",
            500,
        )


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>")
@jwt_required()
def get_campaign_v2_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        result = get_campaign_v2(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2QueryValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/commercial-attribution"
)
@jwt_required()
def get_campaign_v2_commercial_attribution_endpoint(campaign_id: int):
    """Read-only outcome correlation; does not mutate campaign or contact provider."""
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        report = build_campaign_v2_commercial_attribution(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(report), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QueryValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        current_app.logger.exception("Error en atribución comercial Campaign V2")
        return _error("Falló la consulta de atribución comercial.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/reporting/export")
@jwt_required()
def export_campaign_v2_reporting_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        consolidated_fields = {
            "observed_from",
            "observed_to",
            "purpose",
            "source",
            "provider",
            "snapshot_status",
        }
        _validate_query_args({"campaign_id", *consolidated_fields})
        allowed_scope = _campaign_v2_allowed_sucursal_keys(access)
        campaign_id_raw = request.args.get("campaign_id")
        generated_at = datetime.now(timezone.utc)

        if campaign_id_raw is not None:
            mixed = sorted(
                field
                for field in consolidated_fields
                if field in request.args
            )
            if mixed:
                raise MarketingCampaignV2RouteValidationError(
                    "campaign_id no puede combinarse con filtros consolidados."
                )
            campaign_id = _parse_positive_query_int(
                campaign_id_raw,
                field_name="campaign_id",
            )
            report = build_campaign_v2_individual_report(
                campaign_id=campaign_id,
                allowed_sucursal_keys=allowed_scope,
                session=db.session,
            )
            evolution = [
                {
                    "campaign_id": int(report["campaign"]["id"]),
                    "campaign_name": report["campaign"]["name"],
                    **row,
                }
                for row in report["evolution"]
            ]
            output, filename = build_campaign_v2_reporting_excel(
                report_type="INDIVIDUAL",
                report=report,
                evolution=evolution,
                scope=report["dimensions"]["scope"],
                generated_at=generated_at,
            )
        else:
            dataset = build_campaign_v2_reporting_export_dataset(
                allowed_sucursal_keys=allowed_scope,
                filters={
                    "observed_from": request.args.get("observed_from"),
                    "observed_to": request.args.get("observed_to"),
                    "purpose": request.args.get("purpose"),
                    "source": request.args.get("source"),
                    "provider": request.args.get("provider"),
                    "snapshot_status": request.args.get("snapshot_status"),
                },
                session=db.session,
            )
            output, filename = build_campaign_v2_reporting_excel(
                report_type=dataset["report_type"],
                report=dataset["report"],
                evolution=dataset["evolution"],
                scope=dataset["scope"],
                generated_at=generated_at,
            )

        return send_file(
            output,
            as_attachment=True,
            download_name=filename,
            mimetype=XLSX_MIMETYPE,
        )
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2ReportingValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la exportación XLSX de Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/performance")
@jwt_required()
def get_campaign_v2_performance_endpoint():
    """M1 read-only child-level delivery, frequency and estimated cost."""
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args({"from", "to"})
        result = build_campaign_v2_performance(
            from_date=request.args.get("from"),
            to_date=request.args.get("to"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError,
            CampaignV2PerformanceValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        current_app.logger.exception("M1 Campaign V2 performance failed")
        return _error("No fue posible calcular el desempeño de campañas.", 500)


@marketing_campaign_v2_bp.get("/iventas-consumption")
@jwt_required()
def get_iventas_consumption_endpoint():
    from datetime import date
    from app.integrations.iventas.costs_client import validate_period
    from app.services.marketing_iventas_consumption_query import read_dispatch_cohort
    from app.services.marketing_iventas_consumption_snapshot import read_latest_observation, read_dashboard_history
    from app.services.marketing_iventas_inventory_snapshot import read_latest_inventory
    from app.services.marketing_iventas_consumption_service import compare_dispatch_cohort, attach_cost_estimates
    try:
        user, access = _resolve_campaign_v2_request()
        _require_campaign_v2_global_management(access)
        if str(user.username or "").strip().upper() != "ADMICORP":
            raise MarketingAuthorizationError("Consumo iVentas: acceso piloto restringido.")
        _validate_query_args({"from", "to", "history"})
        if request.args.getlist("history") not in ([], ["1"]):
            return _error("Selector de historial invalido.", 400)
        if any(len(request.args.getlist(key)) != 1 for key in ("from", "to")):
            return _error("Se requieren dos fechas.", 400)
        start = date.fromisoformat(request.args["from"])
        end = date.fromisoformat(request.args["to"])
        validate_period(start, end)
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (ValueError, MarketingCampaignV2RouteValidationError):
        return _error("Periodo de consumo invalido.", 400)
    try:
        provider = read_latest_observation(db.session, start, end)
        inventory = read_latest_inventory(db.session)
        cohort = attach_cost_estimates(read_dispatch_cohort(db.session, start, end, inventory=inventory), provider)
        if cohort["stats_as_of"] is not None:
            cohort["stats_as_of"] = cohort["stats_as_of"].isoformat()
        comparison = compare_dispatch_cohort(provider, cohort["totals"]) if provider else None
        result = {"provider": provider, "suite": cohort, "comparison": comparison}
        if request.args.get("history") == "1":
            result["history"] = read_dashboard_history(db.session, start, end, provider)
            from app.services.marketing_iventas_fx_service import attach_dashboard_fix
            attach_dashboard_fix(db.session, result, start, end)
        return jsonify(result), 200
    except Exception:
        current_app.logger.exception("iVentas consumption report failed")
        return _error("No fue posible consultar consumo iVentas.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/reporting")
@jwt_required()
def get_campaign_v2_reporting_endpoint():
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(
            {
                "observed_from",
                "observed_to",
                "purpose",
                "source",
                "provider",
                "snapshot_status",
            }
        )
        result = build_campaign_v2_consolidated_report(
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            filters={
                "observed_from": request.args.get("observed_from"),
                "observed_to": request.args.get("observed_to"),
                "purpose": request.args.get("purpose"),
                "source": request.args.get("source"),
                "provider": request.args.get("provider"),
                "snapshot_status": request.args.get("snapshot_status"),
            },
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2ReportingValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló el reporting consolidado de Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/report"
)
@jwt_required()
def get_campaign_v2_report_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        result = build_campaign_v2_individual_report(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló el reporte individual de Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/provider-stats"
)
@jwt_required()
def get_campaign_v2_provider_stats_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        result = get_campaign_v2_provider_stats(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2ProviderStatsUnboundError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2ProviderStatsUnsupportedError:
        return _error("Campaign provider no soportado.", 422)
    except MarketingCampaignV2ProviderStatsUpstreamError as exc:
        return _provider_stats_upstream_response(exc)
    except Exception:
        return _error(
            "Falló la consulta de provider stats de Campaign V2.",
            500,
        )


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/provider-stats/snapshots"
)
@jwt_required()
def capture_campaign_v2_provider_stats_snapshot_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        payload = request.get_json(silent=True)
        if payload not in (None, {}):
            raise MarketingCampaignV2RouteValidationError(
                "La captura de provider stats no acepta payload."
            )
        result = capture_campaign_v2_provider_stats_snapshot(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2ProviderStatsUnboundError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2ProviderStatsUnsupportedError:
        return _error("Campaign provider no soportado.", 422)
    except MarketingCampaignV2ProviderStatsUpstreamError as exc:
        return _provider_stats_upstream_response(exc)
    except MarketingCampaignV2ProviderStatsSnapshotPersistenceError:
        return _error("No fue posible persistir provider stats.", 500)
    except Exception:
        return _error("Falló la captura de provider stats.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/provider-stats/snapshots"
)
@jwt_required()
def list_campaign_v2_provider_stats_snapshots_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        result = list_campaign_v2_provider_stats_snapshots(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de snapshots provider stats.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/provider-stats/snapshots/latest"
)
@jwt_required()
def latest_campaign_v2_provider_stats_snapshot_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        result = get_latest_campaign_v2_provider_stats_snapshot(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        if result is None:
            return _error("No hay snapshots provider stats.", 404)
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta del último snapshot provider stats.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/followup/preview")
@jwt_required()
def campaign_v2_followup_preview_endpoint(campaign_id: int):
    """Read-only OR preview. No cohort is persisted and no provider is contacted."""
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        payload = _parse_payload({"selected_statuses", "expected_snapshot_id"})
        result = build_followup_preview(
            source_campaign_id=campaign_id,
            selected_statuses=payload.get("selected_statuses"),
            expected_snapshot_id=payload.get("expected_snapshot_id"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
        FollowupPreviewValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except (FollowupPreviewUnavailableError, FollowupPreviewConflictError) as exc:
        return _error(str(exc), 409)
    except Exception:
        return _error("Falló el preview de seguimiento Campaign V2.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/followup/freeze")
@jwt_required()
def campaign_v2_followup_freeze_endpoint(campaign_id: int):
    """Freeze selected recipients atomically, never authorize outbound."""
    try:
        user, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        payload = _parse_payload({
            "name", "selected_statuses", "source_snapshot_id",
            "expected_preview_fingerprint", "expected_recipient_count",
        })
        result = freeze_followup_campaign(
            source_campaign_id=campaign_id,
            name=payload.get("name"),
            selected_statuses=payload.get("selected_statuses"),
            source_snapshot_id=payload.get("source_snapshot_id"),
            expected_preview_fingerprint=payload.get("expected_preview_fingerprint"),
            expected_recipient_count=payload.get("expected_recipient_count"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
        FollowupFreezeValidationError,
        FollowupPreviewValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except FollowupFreezeConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Falló el congelamiento de seguimiento Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/export-package")
@jwt_required()
def export_campaign_v2_delivery_package_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        file_bytes, filename = export_campaign_v2_delivery_package(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return send_file(
            BytesIO(file_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype=campaign_v2_delivery_export_mimetype(filename),
        )
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la exportación manual de Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/sendable-export-package"
)
@jwt_required()
def export_campaign_v2_sendable_package_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args(set())
        file_bytes, filename = export_campaign_v2_sendable_package(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return send_file(
            BytesIO(file_bytes),
            as_attachment=True,
            download_name=filename,
            mimetype=campaign_v2_delivery_export_mimetype(filename),
        )
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la exportación de lista para envío.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/recipients")
@jwt_required()
def list_campaign_v2_recipients_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        _validate_query_args({"page", "page_size", "provider_status"})
        result = list_campaign_v2_recipients(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            page=request.args.get("page", 1),
            page_size=request.args.get("page_size", 50),
            provider_status=request.args.get("provider_status"),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QueryValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de recipients de Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/recipients/<int:recipient_id>"
)
@jwt_required()
def get_campaign_v2_recipient_endpoint(campaign_id: int, recipient_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        result = get_campaign_v2_recipient(
            campaign_id=campaign_id,
            recipient_id=recipient_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Recipient V2 no encontrado.", 404)
    except MarketingCampaignV2QueryValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta del recipient de Campaign V2.", 500)


@marketing_campaign_v2_bp.patch("/campaigns-v2/<int:campaign_id>/purpose")
@jwt_required()
def update_campaign_v2_purpose_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        payload = _parse_payload({"purpose"})
        result = update_campaign_v2_purpose(
            campaign_id=campaign_id,
            purpose=payload.get("purpose"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QueryValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la actualización de purpose de Campaign V2.", 500)


@marketing_campaign_v2_bp.put(
    "/campaigns-v2/<int:campaign_id>/provider-binding"
)
@jwt_required()
def bind_campaign_v2_provider_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_request()
        payload = _parse_payload(
            {"provider", "provider_campaign_id"}
        )
        result = bind_campaign_v2_provider(
            campaign_id=campaign_id,
            provider=payload.get("provider"),
            provider_campaign_id=payload.get("provider_campaign_id"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2ProviderBindingValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2ProviderBindingConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2ProviderBindingPersistenceError:
        return _error("No fue posible guardar el provider binding.", 500)
    except Exception:
        return _error("Falló el provider binding de Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/templates")
@jwt_required()
def list_campaign_v2_dispatch_templates_endpoint():
    try:
        _, access = _resolve_campaign_v2_preflight_request()
        _validate_query_args({"purpose"})
        rows = list_templates(
            provider=CAMPAIGN_V2_DISPATCH_PROVIDER,
            active_only=True,
            purpose=request.args.get("purpose"),
            session=db.session,
        )
        return jsonify({"rows": rows}), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la consulta de templates Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/templates/admin")
@jwt_required()
def list_campaign_v2_dispatch_templates_admin_endpoint():
    """Local iVentas catalog, including inactive templates. Never calls iVentas."""
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify({
            "rows": list_templates(
                provider=CAMPAIGN_V2_DISPATCH_PROVIDER,
                active_only=False,
                session=db.session,
            )
        }), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló el catálogo administrativo de templates.", 500)


@marketing_campaign_v2_bp.route("/campaigns-v2/dispatch/template-uploads", methods=["GET", "POST"])
@jwt_required()
def manage_campaign_v2_template_uploads():
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        enabled = template_upload_enabled()
        if request.method == "GET":
            return jsonify({"enabled": enabled, "targets": upload_targets(), "rows": upload_history()}), 200
        if not enabled:
            return _error("La carga de plantillas iVentas está deshabilitada.", 409)
        if request.content_length is not None and request.content_length > MAX_IMAGE_BYTES + 32 * 1024:
            return _error("La solicitud de carga excede el tamaño permitido.", 413)

        payload = request.form.get("template", "")
        if len(payload) > 16 * 1024:
            return _error("La configuración de la plantilla excede el tamaño permitido.", 413)
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise TemplateUploadError("La configuración de la plantilla debe ser un objeto.")
        row = create_upload(data, request.files.get("image"), actor_id=int(user.id))
        return jsonify(serialize_upload(row)), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except json.JSONDecodeError:
        return _error("La configuración de la plantilla no es válida.", 400)
    except TemplateUploadError as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except OSError:
        db.session.rollback()
        current_app.logger.exception("No se pudo publicar la imagen de una plantilla iVentas.")
        return _error("No se pudo publicar la imagen. La carga no se registró.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/catalog-branches")
@jwt_required()
def list_campaign_v2_dispatch_catalog_branches_endpoint():
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        rows = db.session.query(TrackBranchCatalogORM).filter(
            TrackBranchCatalogORM.is_track_active.is_(True),
            TrackBranchCatalogORM.sucursal_id.isnot(None),
        ).order_by(TrackBranchCatalogORM.display_order, TrackBranchCatalogORM.sucursal_canon).all()
        return jsonify({"rows": [
            {
                "sucursal_id": int(row.sucursal_id),
                "sucursal_canon": str(row.sucursal_canon),
                "track_label": str(row.track_label or row.sucursal_canon),
            } for row in rows
        ]}), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló el catálogo de sucursales para dispatch.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/templates")
@jwt_required()
def create_campaign_v2_dispatch_template_endpoint():
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload(
            {
                "provider",
                "template_name",
                "label",
                "is_active",
                "purposes",
                "variables",
                "compatible_channel_ids",
                "metadata",
            }
        )
        result = save_template(
            provider=payload.get("provider", CAMPAIGN_V2_DISPATCH_PROVIDER),
            template_name=payload.get("template_name"),
            label=payload.get("label"),
            is_active=payload.get("is_active"),
            purposes=payload.get("purposes"),
            variables=payload.get("variables"),
            compatible_channel_ids=payload.get("compatible_channel_ids"),
            metadata=payload.get("metadata"),
            actor_user_id=int(user.id),
            require_explicit_channels=True,
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2DispatchConfigConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2DispatchConfigError:
        return _error("No fue posible guardar el template Campaign V2.", 500)


@marketing_campaign_v2_bp.put(
    "/campaigns-v2/dispatch/templates/<int:template_id>"
)
@jwt_required()
def update_campaign_v2_dispatch_template_endpoint(template_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload(
            {
                "provider",
                "template_name",
                "label",
                "is_active",
                "purposes",
                "variables",
                "compatible_channel_ids",
                "metadata",
            }
        )
        result = save_template(
            template_id=template_id,
            provider=payload.get("provider", CAMPAIGN_V2_DISPATCH_PROVIDER),
            template_name=payload.get("template_name"),
            label=payload.get("label"),
            is_active=payload.get("is_active"),
            purposes=payload.get("purposes"),
            variables=payload.get("variables"),
            compatible_channel_ids=payload.get("compatible_channel_ids"),
            metadata=payload.get("metadata"),
            actor_user_id=int(user.id),
            require_explicit_channels=True,
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2DispatchConfigNotFoundError as exc:
        return _error(str(exc), 404)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2DispatchConfigConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2DispatchConfigError:
        return _error("No fue posible guardar el template Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/cost-rates")
@jwt_required()
def list_campaign_v2_cost_rate_revisions_endpoint():
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args({"template_id"})
        raw_id = request.args.get("template_id")
        template_id = (
            _parse_positive_query_int(raw_id, field_name="template_id")
            if raw_id is not None else None
        )
        return jsonify({
            "rows": list_cost_rate_revisions(
                template_id=template_id, session=db.session,
            )
        }), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (CampaignV2BudgetValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló el listado de cotizaciones.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/cost-rates")
@jwt_required()
def create_campaign_v2_cost_rate_revision_endpoint():
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "template_id", "provider_channel_id", "unit_cost_mxn",
            "source_reference",
        })
        row = register_cost_rate_revision(
            template_id=payload.get("template_id"),
            provider_channel_id=payload.get("provider_channel_id"),
            unit_cost_mxn=payload.get("unit_cost_mxn"),
            source_reference=payload.get("source_reference"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(row), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (CampaignV2BudgetValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except CampaignV2BudgetConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        return _error("Falló el registro de cotización.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/approval")
@jwt_required()
def campaign_v2_dispatch_approval_endpoint(campaign_id: int):
    """Cost and capacity approval ONLY. Never creates provider children or sends."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "template_id", "expected_dispatch_fingerprint",
            "expected_quote_fingerprint",
            "expected_recipients", "expected_total_mxn", "pricing_currency", "held_sucursal_canons",
            "held_source_references",
        })
        row = approve_dispatch_reservation(
            campaign_id=campaign_id,
            template_id=payload.get("template_id"),
            expected_dispatch_fingerprint=payload.get("expected_dispatch_fingerprint"),
            expected_quote_fingerprint=payload.get("expected_quote_fingerprint"),
            expected_recipients=payload.get("expected_recipients"),
            expected_total_mxn=payload.get("expected_total_mxn"),
            pricing_currency=payload.get("pricing_currency", "MXN"),
            held_sucursal_canons=payload.get("held_sucursal_canons"),
            held_source_references=payload.get("held_source_references"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(row), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, CampaignV2ApprovalValidationError) as exc:
        return _error(str(exc), 400)
    except (CampaignV2ApprovalConflictError, CampaignV2BudgetValidationError) as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible reservar capacidad Campaign V2.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/dispatch/approval")
@jwt_required()
def campaign_v2_dispatch_approval_state_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(get_dispatch_approval(campaign_id=campaign_id, session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("No fue posible consultar aprobación Campaign V2.", 500)



@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/reauthorize")
@jwt_required()
def campaign_v2_reauthorize_unattempted_endpoint(campaign_id: int):
    """New audited authorization ONLY; never sends or edits original approval."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({"previous_approval_id", "expected_manifest_digest", "confirmation"})
        if payload.get("confirmation") != f"REAUTORIZAR {campaign_id}":
            return _error("Confirmación explícita de reautorización requerida.", 400)
        result = reauthorize_unattempted_dispatch(
            campaign_id=campaign_id,
            previous_approval_id=payload.get("previous_approval_id"),
            expected_manifest_digest=payload.get("expected_manifest_digest"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except CampaignV2ReauthorizationError as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible reautorizar el despacho Campaign V2.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/materialize")
@jwt_required()
def campaign_v2_materialize_manifest_endpoint(campaign_id: int):
    """Persist READY/HELD children ONLY. No provider call, even with kill switch ON."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _parse_payload(set())
        return jsonify(materialize_approved_manifest(
            campaign_id=campaign_id,
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except CampaignV2ApprovalConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible materializar manifiesto Campaign V2.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/executions/<int:execution_id>/escalate"
)
@jwt_required()
def campaign_v2_governed_escalate_endpoint(campaign_id: int, execution_id: int):
    """Manual unknown-outcome escalation; does not call any provider."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "child_id", "expected_manifest_digest", "source_reference", "evidence_note",
        })
        result = escalate_stale_governed_claim(
            campaign_id=campaign_id,
            execution_id=execution_id,
            child_id=payload.get("child_id"),
            expected_manifest_digest=payload.get("expected_manifest_digest"),
            source_reference=payload.get("source_reference"),
            evidence_note=payload.get("evidence_note"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (GovernedReconciliationValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except GovernedReconciliationConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Error al escalar ejecución gobernada.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/executions/<int:execution_id>/resolve"
)
@jwt_required()
def campaign_v2_governed_resolve_endpoint(campaign_id: int, execution_id: int):
    """Record operator-verified provider outcome, never retry or send."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "child_id", "expected_manifest_digest", "resolution",
            "provider_campaign_id", "source_reference", "evidence_note",
        })
        result = record_governed_provider_resolution(
            campaign_id=campaign_id,
            execution_id=execution_id,
            child_id=payload.get("child_id"),
            expected_manifest_digest=payload.get("expected_manifest_digest"),
            resolution=payload.get("resolution"),
            provider_campaign_id=payload.get("provider_campaign_id"),
            source_reference=payload.get("source_reference"),
            evidence_note=payload.get("evidence_note"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (GovernedReconciliationValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except GovernedReconciliationConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Error al resolver ejecución gobernada.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/dispatch/batches"
)
@jwt_required()
def campaign_v2_dispatch_batches_endpoint(campaign_id: int):
    """Durable provider batch summary even if preflight now fails."""
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        # The original scope guard is still applied to the campaign itself.
        get_campaign_v2(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(get_campaign_v2_submit_state(
            campaign_id=campaign_id, session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        db.session.rollback()
        return _error("Error consultando resultados de lotes.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/dispatch/failed/preview"
)
@jwt_required()
def campaign_v2_failed_recovery_preview_endpoint(campaign_id: int):
    """Review exact original recipients with confirmed provider rejections."""
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(preview_failed_cohort(
            source_campaign_id=campaign_id, session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except FailedCohortNotFound as exc:
        return _error(str(exc), 404)
    except (FailedCohortValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except FailedCohortConflict as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No se pudo evaluar la cohorte fallida.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/failed/freeze"
)
@jwt_required()
def campaign_v2_failed_recovery_freeze_endpoint(campaign_id: int):
    """Freeze and audit exact rejected cohort. No iVentas call or approval."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "expected_candidate_fingerprint", "expected_recipient_count",
        })
        result = freeze_failed_cohort(
            source_campaign_id=campaign_id,
            expected_candidate_fingerprint=payload.get("expected_candidate_fingerprint"),
            expected_recipient_count=payload.get("expected_recipient_count"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 201 if result["created"] else 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except FailedCohortNotFound as exc:
        return _error(str(exc), 404)
    except (FailedCohortValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except FailedCohortConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible crear la campaña con fallidas.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/held/<int:child_id>/freeze-derived"
)
@jwt_required()
def campaign_v2_held_freeze_derived_endpoint(campaign_id: int, child_id: int):
    """D3c2: frozen cohort and intent link only, no provider or dispatch."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "intent_id", "expected_candidate_fingerprint", "expected_recipient_count",
        })
        return jsonify(freeze_derived_held_cohort(
            source_campaign_id=campaign_id, source_child_id=child_id,
            intent_id=payload.get("intent_id"),
            expected_candidate_fingerprint=payload.get("expected_candidate_fingerprint"),
            expected_recipient_count=payload.get("expected_recipient_count"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except HeldReleaseNotFound as exc:
        return _error(str(exc), 404)
    except (HeldReleaseValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except HeldReleaseConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Error al congelar cohorte HELD derivada.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/dispatch/held/<int:child_id>/release-preview"
)
@jwt_required()
def campaign_v2_held_release_preview_endpoint(campaign_id: int, child_id: int):
    """D3c1 preflight only; no quota reservation and no send."""
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(preview_held_release(
            campaign_id=campaign_id, child_id=child_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except HeldReleaseNotFound as exc:
        return _error(str(exc), 404)
    except HeldReleaseValidation as exc:
        return _error(str(exc), 400)
    except HeldReleaseConflict as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible revisar elegibilidad del HELD.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/held/<int:child_id>/release-intent"
)
@jwt_required()
def campaign_v2_held_release_intent_endpoint(campaign_id: int, child_id: int):
    """D3c1 immutable request only; never converts a HELD to READY."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "expected_candidate_fingerprint", "expected_recipient_count",
            "source_reference", "reason",
        })
        return jsonify(request_held_release_intent(
            campaign_id=campaign_id, child_id=child_id,
            expected_candidate_fingerprint=payload.get("expected_candidate_fingerprint"),
            expected_recipient_count=payload.get("expected_recipient_count"),
            source_reference=payload.get("source_reference"),
            reason=payload.get("reason"), actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except HeldReleaseNotFound as exc:
        return _error(str(exc), 404)
    except (HeldReleaseValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except HeldReleaseConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible registrar solicitud HELD.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/dispatch/monitor")
@jwt_required()
def campaign_v2_governed_monitor_endpoint(campaign_id: int):
    """Read-only D3a monitor. Never retries, releases HELD or calls provider."""
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(read_governed_dispatch_monitor(
            campaign_id=campaign_id, session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except GovernedMonitorNotFound as exc:
        return _error(str(exc), 404)
    except (GovernedMonitorValidation, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        db.session.rollback()
        return _error("No fue posible consultar monitor gobernado.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/dispatch/execution")
@jwt_required()
def campaign_v2_execution_review_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(review_execution(campaign_id=campaign_id, session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("No fue posible consultar autorización D2c.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/authorize")
@jwt_required()
def campaign_v2_governed_authorize_endpoint(campaign_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "approval_id", "expected_manifest_digest",
            "expected_ready_recipients", "confirm_dispatch",
        })
        result = authorize_governed_dispatch(
            campaign_id=campaign_id, approval_id=payload.get("approval_id"),
            expected_digest=payload.get("expected_manifest_digest"),
            expected_ready_recipients=payload.get("expected_ready_recipients"),
            confirmed=payload.get("confirm_dispatch"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except (GovernedDispatchConflict, CampaignV2ApprovalConflictError,
            MarketingCampaignV2SubmitPreconditionError,
            MarketingCampaignV2SubmitConflictError) as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible autorizar ejecución D2c.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/execute")
@jwt_required()
def campaign_v2_governed_execute_endpoint(campaign_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({
            "execution_id", "child_id", "expected_manifest_digest",
            "operator_password",
        })
        send_enabled = current_app.config.get("CAMPAIGN_V2_PROVIDER_SEND_ENABLED") is True
        governed_enabled = current_app.config.get(
            "CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED", False,
        ) is True
        if not (send_enabled and governed_enabled):
            raise GovernedDispatchDisabled("Envío gobernado deshabilitado.")
        # Step-up authentication is bound to the JWT actor and this exact
        # child/manifest request. No separate unlock, session flag or password
        # persistence exists. Reject BEFORE provider construction or DB claims.
        password = payload.pop("operator_password", None)
        if not _valid_governed_dispatch_password(user, password):
            current_app.logger.warning(
                "Governed dispatch password denied: actor=%s campaign=%s child=%s",
                user.id, campaign_id, payload.get("child_id"),
            )
            return _error("Contraseña de Suite Ultra incorrecta o ausente.", 403)
        current_app.logger.info(
            "Governed dispatch password verified: actor=%s campaign=%s child=%s",
            user.id, campaign_id, payload.get("child_id"),
        )
        provider = IVentasBroadcastProvider(
            api_key=current_app.config.get("IVENTAS_CAMPAIGN_SEND_API_KEY", ""),
            base_url=current_app.config.get(
                "IVENTAS_CAMPAIGN_SEND_API_BASE_URL", "https://rest.iventas.mx",
            ),
        )
        result = execute_governed_child(
            campaign_id=campaign_id,
            execution_id=payload.get("execution_id"),
            child_id=payload.get("child_id"),
            expected_digest=payload.get("expected_manifest_digest"),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            provider=provider, send_enabled=send_enabled,
            governed_enabled=governed_enabled, session=db.session,
        )
        return jsonify(result), 200 if result["status"] == "SUBMITTED" else 502
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except GovernedDispatchDisabled as exc:
        return _error(str(exc), 423)
    except (GovernedDispatchConflict, CampaignV2ApprovalConflictError,
            MarketingCampaignV2SubmitPreconditionError,
            MarketingCampaignV2SubmitConflictError) as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except CampaignProviderConfigurationError as exc:
        return _error(str(exc), 503)
    except Exception:
        db.session.rollback()
        return _error("Error en despacho gobernado; revisar estado antes de reintentar.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/cobranza/send")
@jwt_required()
def campaign_v2_cobranza_one_click_send_endpoint(campaign_id: int):
    """One explicit operator action; schedules existing governed worker only."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({"operator_password", "confirmed"})
        if payload.get("confirmed") is not True:
            return _error("Confirma el envio de cobranza.", 400)
        if not _background_dispatch_enabled():
            return _error("El envio de Campanas V2 no esta disponible.", 423)
        if not _valid_governed_dispatch_password(user, payload.get("operator_password")):
            return _error("Contrasena de Suite Ultra incorrecta o ausente.", 403)
        result = enqueue_cobranza_send(
            campaign_id=campaign_id, actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 202
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except (CobranzaSendConflict, CampaignV2ApprovalConflictError,
            CampaignV2ApprovalValidationError, GovernedDispatchConflict,
            BackgroundJobConflict, BackgroundJobValidation) as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Cobranza one-click dispatch preparation failed")
        return _error("No se pudo preparar el envio; revisa el estado antes de reintentar.", 500)


def _background_dispatch_enabled():
    # All three switches must be explicitly enabled; default is OFF.
    return (
        current_app.config.get("CAMPAIGN_V2_BACKGROUND_DISPATCH_ENABLED") is True
        # Not configurable until M1c worker/fencing has passed safety review.
        and current_app.config.get("CAMPAIGN_V2_BACKGROUND_DISPATCH_WORKER_READY") is True
        and current_app.config.get("CAMPAIGN_V2_PROVIDER_SEND_ENABLED") is True
        and current_app.config.get("CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED") is True
    )


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/jobs")
@jwt_required()
def campaign_v2_background_enqueue_endpoint(campaign_id: int):
    """M1b: register a job; no sending, provider construction or worker."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        if not _background_dispatch_enabled():
            raise BackgroundJobDisabled("Despacho en segundo plano deshabilitado.")
        payload = _parse_payload({
            "approval_id", "execution_id", "expected_manifest_digest",
            "expected_pending_child_ids", "request_key", "confirmation",
            "confirmed", "operator_password",
        })
        password = payload.pop("operator_password", None)
        if not _valid_governed_dispatch_password(user, password):
            return _error("Contraseña incorrecta o ausente.", 403)
        snapshot, created = enqueue_background_job(
            campaign_id=campaign_id, approval_id=payload.get("approval_id"),
            execution_id=payload.get("execution_id"),
            expected_manifest_digest=payload.get("expected_manifest_digest"),
            expected_pending_child_ids=payload.get("expected_pending_child_ids"),
            request_key=payload.get("request_key"),
            confirmation=payload.get("confirmation"),
            confirmed=payload.get("confirmed"), actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(snapshot), 202 if created else 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except BackgroundJobDisabled as exc:
        return _error(str(exc), 423)
    except (MarketingCampaignV2RouteValidationError, BackgroundJobValidation) as exc:
        return _error(str(exc), 400)
    except BackgroundJobNotFound as exc:
        return _error(str(exc), 404)
    except BackgroundJobConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No se pudo registrar la ejecución.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/<int:campaign_id>/dispatch/jobs/<int:job_id>")
@jwt_required()
def campaign_v2_background_get_endpoint(campaign_id: int, job_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify(get_background_job(
            campaign_id=campaign_id, job_id=job_id, actor_user_id=int(user.id),
            session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, BackgroundJobValidation) as exc:
        return _error(str(exc), 400)
    except BackgroundJobNotFound as exc:
        return _error(str(exc), 404)
    except Exception:
        db.session.rollback()
        return _error("No fue posible consultar la ejecución.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/jobs/mine")
@jwt_required()
def campaign_v2_background_mine_endpoint():
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _validate_query_args(set())
        return jsonify({
            "jobs": list_background_jobs(
                operator_user_id=int(user.id), session=db.session,
            ),
            # Read-only capability signal; never a security authorization.
            # Creation still revalidates every switch, step-up and DB grant.
            "background_dispatch_available": _background_dispatch_enabled(),
        }), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, BackgroundJobValidation) as exc:
        return _error(str(exc), 400)
    except Exception:
        db.session.rollback()
        return _error("No fue posible consultar los trabajos.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/<int:campaign_id>/dispatch/jobs/<int:job_id>/stop")
@jwt_required()
def campaign_v2_background_stop_endpoint(campaign_id: int, job_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        _parse_payload(set())
        return jsonify(stop_background_job(
            campaign_id=campaign_id, job_id=job_id, actor_user_id=int(user.id),
            session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, BackgroundJobValidation) as exc:
        return _error(str(exc), 400)
    except BackgroundJobNotFound as exc:
        return _error(str(exc), 404)
    except BackgroundJobConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible detener el trabajo.", 500)


@marketing_campaign_v2_bp.route(
    "/campaigns-v2/<int:campaign_id>/dispatch/template-probes", methods=["GET", "POST"]
)
@jwt_required()
def campaign_v2_template_probes_endpoint(campaign_id: int):
    """Prepare QA cohorts or read their matrix. This route NEVER sends."""
    from app.services.marketing_campaign_v2_template_probe_service import (
        prepare_template_probes, template_probe_matrix,
        TemplateProbeValidation, TemplateProbeConflict,
    )
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_management(access)
        _require_campaign_v2_preflight(access)
        _require_campaign_v2_send(access)
        if request.method == "GET":
            template_id = request.args.get("template_id", type=int)
            return jsonify(template_probe_matrix(
                campaign_id=campaign_id, template_id=template_id, session=db.session,
            )), 200
        payload = _parse_payload({
            "template_id", "recipient_name", "phone", "authorization_reference", "confirmed_authorized",
            "selected_channel_ids",
        })
        if "selected_channel_ids" not in payload:
            raise TemplateProbeValidation("Selecciona explícitamente los canales que deseas preparar.")
        return jsonify(prepare_template_probes(
            campaign_id=campaign_id, template_id=payload.get("template_id"),
            recipient_name=payload.get("recipient_name"), phone=payload.get("phone"),
            authorization_reference=payload.get("authorization_reference"),
            confirmed_authorized=payload.get("confirmed_authorized"),
            actor_user_id=int(user.id), session=db.session,
            selected_channel_ids=payload.get("selected_channel_ids"),
        )), 200
    except MarketingCampaignV2DispatchConfigNotFoundError as exc:
        db.session.rollback()
        return _error(str(exc), 404)
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (TemplateProbeValidation, MarketingCampaignV2RouteValidationError,
            MarketingCampaignV2QAManualValidationError,
            MarketingCampaignV2DispatchConfigValidationError) as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except (TemplateProbeConflict, MarketingCampaignV2QAManualConflictError) as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible preparar o consultar pruebas. Actualiza antes de reintentar.", 500)


@marketing_campaign_v2_bp.route(
    "/campaigns-v2/dispatch/template-certifications/<int:template_id>", methods=["GET", "POST"]
)
@jwt_required()
def campaign_v2_catalog_template_certifications_endpoint(template_id: int):
    """Manage reusable template/channel QA directly from the catalog. Never sends."""
    from app.services.marketing_campaign_v2_template_probe_service import (
        prepare_template_probes, template_probe_matrix,
        TemplateProbeValidation, TemplateProbeConflict,
    )
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_management(access)
        _require_campaign_v2_preflight(access)
        _require_campaign_v2_send(access)
        if request.method == "GET":
            return jsonify(template_probe_matrix(
                campaign_id=None, template_id=template_id, session=db.session,
            )), 200
        payload = _parse_payload({
            "recipient_name", "phone", "authorization_reference", "confirmed_authorized",
            "selected_channel_ids",
        })
        if "selected_channel_ids" not in payload:
            raise TemplateProbeValidation("Selecciona explícitamente los canales que deseas preparar.")
        return jsonify(prepare_template_probes(
            campaign_id=None, template_id=template_id,
            recipient_name=payload.get("recipient_name"), phone=payload.get("phone"),
            authorization_reference=payload.get("authorization_reference"),
            confirmed_authorized=payload.get("confirmed_authorized"),
            actor_user_id=int(user.id), session=db.session,
            selected_channel_ids=payload["selected_channel_ids"],
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (TemplateProbeValidation, MarketingCampaignV2RouteValidationError,
            MarketingCampaignV2QAManualValidationError,
            MarketingCampaignV2DispatchConfigValidationError) as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except (TemplateProbeConflict, MarketingCampaignV2QAManualConflictError) as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible consultar o preparar la certificación.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/jobs/<int:job_id>/resolve-unattempted"
)
@jwt_required()
def campaign_v2_background_resolve_unattempted_endpoint(campaign_id: int, job_id: int):
    """Operator-confirmed NO-HTTP evidence; never resumes or sends a job."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        payload = _parse_payload({"confirmation", "operator_password"})
        password = payload.pop("operator_password", None)
        if not _valid_governed_dispatch_password(user, password):
            return _error("Contraseña incorrecta o ausente.", 403)
        get_campaign_v2(
            campaign_id=campaign_id,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(resolve_unattempted_review(
            campaign_id=campaign_id, job_id=job_id,
            actor_user_id=int(user.id), confirmation=payload.get("confirmation"),
            session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaña no encontrada.", 404)
    except (MarketingCampaignV2RouteValidationError, BackgroundJobValidation) as exc:
        return _error(str(exc), 400)
    except BackgroundJobNotFound as exc:
        return _error(str(exc), 404)
    except BackgroundJobConflict as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No se pudo verificar la ausencia de envíos.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/qa-manual/preview")
@jwt_required()
def preview_campaign_v2_qa_http_endpoint():
    """Issue 856 C: one-recipient operator preview, no database writes or sends."""
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_management(access)
        _require_campaign_v2_preflight(access)
        payload = _parse_payload({
            "name", "purpose", "sucursal_id", "provider_channel_id", "recipients",
        })
        return jsonify(preview_qa_manual_http(
            name=payload.get("name"),
            purpose=payload.get("purpose"),
            sucursal_id=payload.get("sucursal_id"),
            provider_channel_id=payload.get("provider_channel_id"),
            recipients=payload.get("recipients"), session=db.session,
        )), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QAManualValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("No fue posible preparar Preview QA_MANUAL.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/qa-manual/freeze")
@jwt_required()
def freeze_campaign_v2_qa_http_endpoint():
    """Creates a one-recipient frozen QA cohort, NEVER submits to iVentas."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_management(access)
        _require_campaign_v2_preflight(access)
        payload = _parse_payload({
            "name", "purpose", "sucursal_id", "provider_channel_id", "recipients",
            "expected_preview_fingerprint", "expected_channel_binding_id",
            "confirm_freeze",
        })
        return jsonify(freeze_qa_manual_http(
            name=payload.get("name"),
            purpose=payload.get("purpose"),
            sucursal_id=payload.get("sucursal_id"),
            provider_channel_id=payload.get("provider_channel_id"),
            recipients=payload.get("recipients"),
            expected_preview_fingerprint=payload.get("expected_preview_fingerprint"),
            expected_channel_binding_id=payload.get("expected_channel_binding_id"),
            confirm_freeze=payload.get("confirm_freeze"),
            actor_user_id=int(user.id), session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, MarketingCampaignV2QAManualValidationError) as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2QAManualConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2QAManualPersistenceError:
        return _error("Error al persistir cohorte QA_MANUAL.", 500)
    except Exception:
        db.session.rollback()
        return _error("No fue posible congelar QA_MANUAL; verifica el estado antes de reintentar.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/portfolio-review")
@jwt_required()
def campaign_v2_portfolio_review_endpoint():
    """Issue 856 B3: no writes/provider requests; only global dispatch admins."""
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify(list_portfolio_review(session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("No fue posible auditar cobertura de canales Meta.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/channel-portfolio-evidence")
@jwt_required()
def list_campaign_v2_channel_portfolio_evidence_endpoint():
    """Read-only latest/recent audit history for global dispatch administrators."""
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify(list_channel_portfolio_evidence(session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("No fue posible consultar evidencia de canal-portafolio.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/channel-portfolio-evidence")
@jwt_required()
def register_campaign_v2_channel_portfolio_evidence_endpoint():
    """Record only an operator-declared assertion; never a quota/dispatch policy."""
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "provider_channel_id", "business_id", "waba_id",
            "state", "evidence_kind", "source_reference",
            "expected_revision_id",
        })
        result = register_channel_portfolio_evidence(
            provider_channel_id=payload.get("provider_channel_id"),
            business_id=payload.get("business_id"),
            waba_id=payload.get("waba_id"),
            state=payload.get("state"),
            evidence_kind=payload.get("evidence_kind"),
            source_reference=payload.get("source_reference"),
            expected_revision_id=payload.get("expected_revision_id"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, CampaignV2ChannelPortfolioValidationError) as exc:
        return _error(str(exc), 400)
    except CampaignV2ChannelPortfolioConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible registrar evidencia de canal-portafolio.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/portfolio-references")
@jwt_required()
def list_campaign_v2_portfolio_references_endpoint():
    """Global dispatch admins only: identity catalogue, never Meta verification."""
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify(list_portfolio_references(session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("No fue posible consultar los portafolios declarados.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/portfolio-references")
@jwt_required()
def register_campaign_v2_portfolio_reference_endpoint():
    """Append one unverified business identity reference; never bind a channel."""
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "business_id", "display_name", "app_id", "source_reference",
        })
        result = register_portfolio_reference(
            business_id=payload.get("business_id"),
            display_name=payload.get("display_name"),
            app_id=payload.get("app_id"),
            source_reference=payload.get("source_reference"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (MarketingCampaignV2RouteValidationError, CampaignV2PortfolioReferenceValidationError) as exc:
        return _error(str(exc), 400)
    except CampaignV2PortfolioReferenceConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("No fue posible registrar la referencia de portafolio.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/quota-evidence")
@jwt_required()
def list_campaign_v2_quota_evidence_endpoint():
    try:
        _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify(list_quota_evidence(session=db.session)), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2RouteValidationError as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló consulta de evidencia de cupos.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/quota-policies")
@jwt_required()
def register_campaign_v2_quota_policy_endpoint():
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "provider_channel_id", "portfolio_key", "account_key",
            "phone_alias", "nominal_channel_limit", "reset_timezone",
            "operational_channel_cap", "operational_portfolio_cap",
            "source_reference",
        })
        return jsonify(register_quota_policy(
            provider_channel_id=payload.get("provider_channel_id"),
            portfolio_key=payload.get("portfolio_key"),
            account_key=payload.get("account_key"),
            phone_alias=payload.get("phone_alias"),
            nominal_channel_limit=payload.get("nominal_channel_limit"),
            operational_channel_cap=payload.get("operational_channel_cap"),
            operational_portfolio_cap=payload.get("operational_portfolio_cap"),
            reset_timezone=payload.get("reset_timezone"),
            source_reference=payload.get("source_reference"),
            actor_user_id=int(user.id), session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (CampaignV2QuotaValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except CampaignV2QuotaConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        return _error("No se pudo registrar política de cuotas.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/quota-attestations")
@jwt_required()
def register_campaign_v2_quota_attestation_endpoint():
    try:
        user, _ = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "scope_kind", "scope_key", "observed_at", "expires_at",
            "window_ends_at", "remaining_messages", "source_reference",
        })
        return jsonify(register_quota_capacity(
            scope_kind=payload.get("scope_kind"),
            scope_key=payload.get("scope_key"),
            observed_at=payload.get("observed_at"),
            expires_at=payload.get("expires_at"),
            window_ends_at=payload.get("window_ends_at"),
            remaining_messages=payload.get("remaining_messages"),
            source_reference=payload.get("source_reference"),
            actor_user_id=int(user.id), session=db.session,
        )), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (CampaignV2QuotaValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except CampaignV2QuotaConflictError as exc:
        return _error(str(exc), 409)
    except Exception:
        return _error("No se pudo registrar evidencia de cupo.", 500)


@marketing_campaign_v2_bp.get("/campaigns-v2/dispatch/channel-bindings")
@jwt_required()
def list_campaign_v2_channel_bindings_endpoint():
    try:
        _, access = _resolve_campaign_v2_dispatch_config_request()
        _validate_query_args(set())
        return jsonify(
            {
                "rows": list_channel_bindings(
                    provider=CAMPAIGN_V2_DISPATCH_PROVIDER,
                    active_only=False,
                    session=db.session,
                )
            }
        ), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except Exception:
        return _error("Falló la consulta de channels Campaign V2.", 500)


@marketing_campaign_v2_bp.post("/campaigns-v2/dispatch/channel-bindings")
@jwt_required()
def create_campaign_v2_channel_binding_endpoint():
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload(
            {
                "provider",
                "sucursal_id",
                "provider_channel_id",
                "is_active",
                "is_default",
                "metadata",
            }
        )
        result = save_channel_binding(
            provider=payload.get("provider", CAMPAIGN_V2_DISPATCH_PROVIDER),
            sucursal_id=payload.get("sucursal_id"),
            provider_channel_id=payload.get("provider_channel_id"),
            is_active=payload.get("is_active"),
            is_default=payload.get("is_default"),
            metadata=payload.get("metadata"),
            actor_user_id=int(user.id),
            require_immutable_history=True,
            session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2DispatchConfigConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2DispatchConfigError:
        return _error("No fue posible guardar el channel Campaign V2.", 500)


@marketing_campaign_v2_bp.put(
    "/campaigns-v2/dispatch/channel-bindings/<int:binding_id>"
)
@jwt_required()
def update_campaign_v2_channel_binding_endpoint(binding_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload(
            {
                "provider",
                "sucursal_id",
                "provider_channel_id",
                "is_active",
                "is_default",
                "metadata",
            }
        )
        result = save_channel_binding(
            binding_id=binding_id,
            provider=payload.get("provider", CAMPAIGN_V2_DISPATCH_PROVIDER),
            sucursal_id=payload.get("sucursal_id"),
            provider_channel_id=payload.get("provider_channel_id"),
            is_active=payload.get("is_active"),
            is_default=payload.get("is_default"),
            metadata=payload.get("metadata"),
            actor_user_id=int(user.id),
            require_immutable_history=True,
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2DispatchConfigNotFoundError as exc:
        return _error(str(exc), 404)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2DispatchConfigConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2DispatchConfigError:
        return _error("No fue posible guardar el channel Campaign V2.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/provider-campaigns/<int:child_id>/reconcile"
)
@jwt_required()
def campaign_v2_provider_child_reconcile_endpoint(child_id: int):
    try:
        user, access = _resolve_campaign_v2_reconciliation_request()
        payload = _parse_payload(
            {
                "resolution",
                "provider_campaign_id",
                "note",
            }
        )
        result = reconcile_campaign_v2_provider_child(
            child_id=child_id,
            resolution=payload.get("resolution"),
            provider_campaign_id=payload.get("provider_campaign_id"),
            note=payload.get("note"),
            actor_user_id=int(user.id),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2ReconciliationNotFoundError as exc:
        return _error(str(exc), 404)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2ReconciliationValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except MarketingCampaignV2ReconciliationConflictError as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2ReconciliationPersistenceError:
        return _error(
            "No fue posible persistir la reconciliación Campaign V2.",
            500,
        )
    except Exception:
        return _error("Falló la reconciliación Campaign V2.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/provider-campaigns/<int:child_id>/retry"
)
@jwt_required()
def campaign_v2_provider_child_retry_endpoint(child_id: int):
    try:
        user, access = _resolve_campaign_v2_reconciliation_request()
        _parse_payload(set())

        send_enabled = bool(
            current_app.config.get(
                "CAMPAIGN_V2_PROVIDER_SEND_ENABLED",
                False,
            )
        )
        if current_app.config.get("CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED") is True:
            raise MarketingCampaignV2SafeRetryDisabledError(
                "Retry legado deshabilitado durante despacho gobernado."
            )
        if not send_enabled:
            raise MarketingCampaignV2SafeRetryDisabledError(
                "El retry Campaign V2 está deshabilitado por kill switch."
            )

        provider = IVentasBroadcastProvider(
            api_key=current_app.config.get(
                "IVENTAS_CAMPAIGN_SEND_API_KEY",
                "",
            ),
            base_url=current_app.config.get(
                "IVENTAS_CAMPAIGN_SEND_API_BASE_URL",
                "https://rest.iventas.mx",
            ),
        )
        result = retry_campaign_v2_provider_child(
            child_id=child_id,
            actor_user_id=int(user.id),
            provider=provider,
            send_enabled=send_enabled,
            session=db.session,
        )
        status = (
            200
            if result.get("status") in {"SUBMITTED", "SCHEDULED"}
            else 502
        )
        return jsonify(result), status
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2SafeRetryNotFoundError as exc:
        return _error(str(exc), 404)
    except MarketingCampaignV2SafeRetryDisabledError as exc:
        return _error(str(exc), 423)
    except CampaignProviderConfigurationError as exc:
        return _error(str(exc), 503)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2SafeRetryValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except (
        MarketingCampaignV2SafeRetryPreconditionError,
        MarketingCampaignV2SafeRetryConflictError,
    ) as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2SafeRetryPersistenceError:
        return _error(
            "No fue posible persistir el retry Campaign V2.",
            500,
        )
    except Exception:
        return _error("Falló el retry Campaign V2.", 500)


@marketing_campaign_v2_bp.get(
    "/campaigns-v2/<int:campaign_id>/preparation/branches"
)
@jwt_required()
def campaign_v2_branch_diagnostics_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_preflight_request()
        _validate_query_args({"page", "page_size"})
        page = _parse_positive_query_int(
            request.args.get("page", "1"), field_name="page",
        )
        page_size = _parse_positive_query_int(
            request.args.get("page_size", "25"), field_name="page_size",
        )
        report = review_ambiguous_branches(
            campaign_id=campaign_id, page=page, page_size=page_size,
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(report), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (CampaignV2PreparationValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló diagnóstico de sucursales congeladas.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/preparation/branches/exclude"
)
@jwt_required()
def campaign_v2_exclude_ambiguous_branches_endpoint(campaign_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "expected_fingerprint", "expected_count", "allow_bulk",
        })
        result = apply_ambiguous_branch_exclusions(
            campaign_id=campaign_id,
            expected_fingerprint=payload.get("expected_fingerprint"),
            expected_count=payload.get("expected_count"),
            actor_user_id=int(user.id),
            allow_bulk=payload.get("allow_bulk", False),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except CampaignV2PreparationValidationError as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Falló exclusión auditada de sucursales ambiguas.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/preparation/previous/review"
)
@jwt_required()
def campaign_v2_previous_contacts_review_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_preflight_request()
        payload = _parse_payload({"source_campaign_ids"})
        result = review_previous_contacts(
            campaign_id=campaign_id,
            source_campaign_ids=payload.get("source_campaign_ids"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except (CampaignV2PreparationValidationError, MarketingCampaignV2RouteValidationError) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló la revisión de contactos previos.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/preparation/previous/exclude"
)
@jwt_required()
def campaign_v2_previous_contacts_apply_endpoint(campaign_id: int):
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        payload = _parse_payload({
            "source_campaign_ids", "expected_fingerprint",
            "expected_count", "allow_bulk",
        })
        result = apply_previous_contacts(
            campaign_id=campaign_id,
            source_campaign_ids=payload.get("source_campaign_ids"),
            expected_fingerprint=payload.get("expected_fingerprint"),
            expected_count=payload.get("expected_count"),
            actor_user_id=int(user.id),
            allow_bulk=payload.get("allow_bulk", False),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            session=db.session,
        )
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2RouteValidationError as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except CampaignV2PreparationValidationError as exc:
        db.session.rollback()
        return _error(str(exc), 409)
    except Exception:
        db.session.rollback()
        return _error("Falló exclusión auditada de campañas anteriores.", 500)



@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/dispatch/template-evidence"
)
@jwt_required()
def register_campaign_v2_provider_template_evidence_endpoint(campaign_id: int):
    """Record scoped provider inventory proof; never approve, reserve or send."""
    try:
        user, access = _resolve_campaign_v2_dispatch_config_request()
        _require_campaign_v2_send(access)
        if request.content_length is not None and request.content_length > 800_000:
            return _error("Inventario iVentas demasiado grande.", 413)
        payload = _parse_payload({
            "template_id", "inventory", "observed_at", "source_reference",
            "confirmed_provider_capture",
        })
        result = register_template_evidence(
            campaign_id=campaign_id,
            template_id=payload.get("template_id"),
            inventory=payload.get("inventory"),
            observed_at=payload.get("observed_at"),
            source_reference=payload.get("source_reference"),
            confirmed_provider_capture=payload.get("confirmed_provider_capture"),
            actor_user_id=int(user.id), session=db.session,
        )
        return jsonify(result), 201
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except (TemplateEvidenceValidation, MarketingCampaignV2RouteValidationError,
            MarketingCampaignV2DispatchConfigValidationError) as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except Exception:
        db.session.rollback()
        return _error("No fue posible guardar la evidencia de plantilla.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/preflight"
)
@jwt_required()
def campaign_v2_preflight_endpoint(campaign_id: int):
    try:
        _, access = _resolve_campaign_v2_preflight_request()
        payload = _parse_payload({"template_id", "schedule"})
        plan = build_campaign_v2_preflight(
            campaign_id=campaign_id,
            template_id=payload.get("template_id"),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            provider=CAMPAIGN_V2_DISPATCH_PROVIDER,
            schedule=payload.get("schedule"),
            session=db.session,
        )
        result = serialize_campaign_v2_preflight(plan)
        # Quote is read-only and never changes the dispatch fingerprint.
        # Protect existing tests/tools that inject a serialized plan stub.
        if hasattr(plan, "batches") and hasattr(plan, "sendable_phones"):
            result["budget"] = estimate_preflight_cost(
                plan=plan, session=db.session,
            )
            if isinstance(plan, CampaignV2PreflightPlan):
                result["budget_usd"] = estimate_automatic_usd_maximum(plan=plan)
        submit_state = get_campaign_v2_submit_state(
            campaign_id=campaign_id,
            session=db.session,
        )
        if isinstance(plan, CampaignV2PreflightPlan):
            result["quota"] = assess_preflight_capacity(
                plan=plan, session=db.session,
            )
        result["submission"] = {
            "enabled": bool(
                current_app.config.get(
                    "CAMPAIGN_V2_PROVIDER_SEND_ENABLED",
                    False,
                )
            ),
            "can_send": bool(
                getattr(access, "can_send_campaigns", False)
            ),
            **submit_state,
        }
        return jsonify(result), 200
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2DispatchConfigNotFoundError as exc:
        return _error(str(exc), 404)
    except MarketingCampaignV2DispatchConfigValidationError as exc:
        return _error(str(exc), 409)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2QueryValidationError,
        MarketingCampaignV2ScheduleValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except Exception:
        return _error("Falló el preflight Campaign V2.", 500)


@marketing_campaign_v2_bp.post(
    "/campaigns-v2/<int:campaign_id>/submit"
)
@jwt_required()
def campaign_v2_submit_endpoint(campaign_id: int):
    try:
        user, access = _resolve_campaign_v2_send_request()
        payload = _parse_payload(
            {
                "template_id",
                "expected_dispatch_fingerprint",
                "schedule",
            }
        )
        send_enabled = bool(
            current_app.config.get(
                "CAMPAIGN_V2_PROVIDER_SEND_ENABLED",
                False,
            )
        )
        # Web mode is exclusive: enabling D2c must not open legacy
        # provider endpoints for unrelated historical campaigns.
        if current_app.config.get("CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED") is True:
            raise MarketingCampaignV2SubmitDisabledError(
                "Submit legado deshabilitado durante despacho gobernado."
            )
        if not send_enabled:
            raise MarketingCampaignV2SubmitDisabledError(
                "El envío Campaign V2 está deshabilitado por kill switch."
            )

        provider = IVentasBroadcastProvider(
            api_key=current_app.config.get(
                "IVENTAS_CAMPAIGN_SEND_API_KEY",
                "",
            ),
            base_url=current_app.config.get(
                "IVENTAS_CAMPAIGN_SEND_API_BASE_URL",
                "https://rest.iventas.mx",
            ),
        )
        result = submit_campaign_v2(
            campaign_id=campaign_id,
            template_id=payload.get("template_id"),
            expected_dispatch_fingerprint=payload.get(
                "expected_dispatch_fingerprint"
            ),
            actor_user_id=int(user.id),
            allowed_sucursal_keys=_campaign_v2_allowed_sucursal_keys(access),
            provider=provider,
            schedule=payload.get("schedule"),
            send_enabled=send_enabled,
            session=db.session,
        )
        body = serialize_campaign_v2_submit_result(result)
        status = 200 if result.all_accepted else 502
        return jsonify(body), status
    except MarketingAuthorizationError as exc:
        return _error(str(exc), 403)
    except MarketingCampaignV2NotFoundError:
        return _error("Campaign V2 no encontrada.", 404)
    except MarketingCampaignV2SubmitDisabledError as exc:
        return _error(str(exc), 423)
    except CampaignProviderConfigurationError as exc:
        return _error(str(exc), 503)
    except (
        MarketingCampaignV2RouteValidationError,
        MarketingCampaignV2SubmitValidationError,
        MarketingCampaignV2ScheduleValidationError,
    ) as exc:
        return _error(str(exc), 400)
    except (
        MarketingCampaignV2SubmitPreconditionError,
        MarketingCampaignV2SubmitConflictError,
        MarketingCampaignV2DispatchConfigValidationError,
    ) as exc:
        return _error(str(exc), 409)
    except MarketingCampaignV2DispatchConfigNotFoundError as exc:
        return _error(str(exc), 404)
    except MarketingCampaignV2SubmitPersistenceError:
        return _error("No fue posible persistir el submit Campaign V2.", 500)
    except Exception:
        return _error("Falló el submit Campaign V2.", 500)


def _get_current_campaign_v2_user() -> UserORM:
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError) as exc:
        raise MarketingAuthorizationError(
            "Identidad de usuario inválida."
        ) from exc
    user = UserORM.get_by_id(user_id)
    if user is None:
        raise MarketingAuthorizationError("Usuario no encontrado.")
    return user


def _resolve_request_access():
    user = _get_current_campaign_v2_user()
    return user, resolve_marketing_access(user)


def _resolve_campaign_v2_request():
    user, access = _resolve_request_access()
    _require_campaign_v2_management(access)
    return user, access


def _resolve_campaign_v2_preflight_request():
    user, access = _resolve_request_access()
    _require_campaign_v2_preflight(access)
    return user, access


def _resolve_campaign_v2_dispatch_config_request():
    user, access = _resolve_request_access()
    _require_campaign_v2_dispatch_config(access)
    _require_campaign_v2_global_management(access)
    return user, access


def _resolve_campaign_v2_send_request():
    user, access = _resolve_request_access()
    _require_campaign_v2_send(access)
    return user, access


def _resolve_campaign_v2_reconciliation_request():
    user, access = _resolve_request_access()
    _require_campaign_v2_send(access)
    _require_campaign_v2_global_management(access)
    return user, access


def _require_campaign_v2_management(access) -> None:
    if not getattr(access, "can_manage_campaigns", False):
        raise MarketingAuthorizationError(
            "No autorizado para gestionar Campaign V2."
        )


def _require_campaign_v2_preflight(access) -> None:
    if not getattr(access, "can_preflight_campaigns", False):
        raise MarketingAuthorizationError(
            "No autorizado para preparar envíos Campaign V2."
        )


def _require_campaign_v2_dispatch_config(access) -> None:
    if not getattr(access, "can_manage_dispatch_config", False):
        raise MarketingAuthorizationError(
            "No autorizado para configurar dispatch Campaign V2."
        )


def _require_campaign_v2_send(access) -> None:
    if not getattr(access, "can_send_campaigns", False):
        raise MarketingAuthorizationError(
            "No autorizado para enviar Campaign V2."
        )


def _valid_governed_dispatch_password(user: UserORM, password: Any) -> bool:
    """Reauthenticate the exact JWT actor using the existing login hash."""
    if (not isinstance(password, str) or not password or len(password) > 256):
        return False
    checker = getattr(user, "verify_password", None)
    if not callable(checker):
        return False
    try:
        return checker(password) is True
    except (TypeError, ValueError):
        # Fail closed on malformed stored hashes; never log supplied secrets.
        return False


def _require_campaign_v2_global_management(access) -> None:
    if not getattr(access, "is_global", False):
        raise MarketingAuthorizationError(
            "La operación Campaign V2 requiere alcance global."
        )


def _campaign_v2_branch_options(allowed_sucursal_keys: tuple[str, ...] | None) -> list[str]:
    rows = (
        db.session.query(TrackBranchCatalogORM)
        .filter(TrackBranchCatalogORM.is_track_active.is_(True))
        .all()
    )
    return sorted({
        str(row.track_label).strip()
        for row in rows
        if row.track_label
        and (
            allowed_sucursal_keys is None
            or audience.current_status.normalize_socios_vencidos_branch_key(row.track_label)
            in allowed_sucursal_keys
        )
    })


def _campaign_v2_allowed_sucursal_keys(access) -> tuple[str, ...] | None:
    if access.is_global:
        return None
    mapping = marketing_branch_keys_by_sucursal_ids(
        sucursal_ids=access.branch_ids,
        session=db.session,
    )
    keys = tuple(sorted(set(mapping.values())))
    if not keys:
        raise MarketingAuthorizationError(
            "No hay sucursales Campaign V2 dentro del alcance del usuario."
        )
    return keys


def _reject_ambiguous_history_payload(payload: dict[str, Any]) -> None:
    if (
        "history_exclusion" in payload
        and "historical_targeting" in payload
    ):
        raise MarketingCampaignV2RouteValidationError(
            "history_exclusion y historical_targeting no pueden enviarse juntos."
        )


def _parse_payload(allowed_fields: set[str]) -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise MarketingCampaignV2RouteValidationError(
            "El payload JSON debe ser un objeto."
        )
    unknown = sorted(set(payload) - allowed_fields)
    if unknown:
        raise MarketingCampaignV2RouteValidationError(
            "Campos no permitidos: " + ", ".join(unknown) + "."
        )
    return payload


def _validate_query_args(allowed_fields: set[str]) -> None:
    unknown = sorted(set(request.args.keys()) - allowed_fields)
    if unknown:
        raise MarketingCampaignV2RouteValidationError(
            "Parámetros no permitidos: " + ", ".join(unknown) + "."
        )


def _parse_positive_query_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise MarketingCampaignV2RouteValidationError(
            f"{field_name} debe ser entero positivo."
        )
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise MarketingCampaignV2RouteValidationError(
            f"{field_name} debe ser entero positivo."
        ) from exc
    if parsed <= 0:
        raise MarketingCampaignV2RouteValidationError(
            f"{field_name} debe ser entero positivo."
        )
    return parsed


def _parse_optional_iso_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise MarketingCampaignV2RouteValidationError(
            "observed_before debe ser fecha ISO con zona horaria."
        )
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise MarketingCampaignV2RouteValidationError(
            "observed_before debe ser fecha ISO con zona horaria."
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise MarketingCampaignV2RouteValidationError(
            "observed_before debe incluir zona horaria."
        )
    return parsed


def _provider_stats_upstream_response(
    exc: MarketingCampaignV2ProviderStatsUpstreamError,
):
    status = 503 if exc.retryable else 502
    response = jsonify(
        {
            "status": "error",
            "message": "No fue posible obtener stats del provider.",
        }
    )
    if exc.retry_after_seconds is not None:
        response.headers["Retry-After"] = str(
            max(0, int(exc.retry_after_seconds))
        )
    return response, status


def _error(message: str, status: int):
    return jsonify({"status": "error", "message": message}), status
