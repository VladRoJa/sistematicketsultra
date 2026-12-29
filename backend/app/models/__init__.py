# app\models\__init__.py

# -------------------------------------------------------------------------------
# MODELOS: Inicialización de Modelos del Sistema
# -------------------------------------------------------------------------------

from .automation_control import SystemWorkerHeartbeatORM, GascaSmsHealthPulseORM
from .track_equivalent_config import (
    TrackEquivalentStateORM, TrackEquivalentAuditORM, TrackEquivalentCategoryORM,
    TrackEquivalentFactorORM, TrackEquivalentAssignmentORM, TrackEquivalentOperatingMonthORM,
)
from .ticket_model import Ticket
from .ticket_sucursal_alcance import TicketSucursalAlcanceORM
from .ticket_attachment import TicketAttachmentORM
from .ticket_aparato import TicketAparatoORM
from .support_chat import SupportAttachmentORM, SupportConversationORM, SupportMessageORM, SupportPushDeviceORM, SupportReadMarkORM
from .user_model import UserORM
from .auth_refresh_session import AuthRefreshSessionORM
from .google_ads_oauth import GoogleAdsOAuthCredentialORM
from .google_ads_daily import GoogleAdsDailyMetricORM
from .google_ads_ad_group_daily import GoogleAdsAdGroupDailyMetricORM
from .google_ads_branch_identity_mapping import GoogleAdsBranchIdentityMappingORM
from .google_ads_m6_continuity import (
    GoogleAdsBranchApprovalVersionORM,
    GoogleAdsBranchApprovedIdentityORM,
)
from .google_ads_m6_daily_publication import GoogleAdsM6DailyPublicationORM
from .google_ads_m6_correction_decision import GoogleAdsM6CorrectionDecisionORM
from .google_ads_m6_correction_promotion import GoogleAdsM6CorrectionPromotionORM
from .google_ads_m6_correction import (
    GoogleAdsM6CorrectionCaseORM,
    GoogleAdsM6CorrectionCampaignORM,
    GoogleAdsM6CorrectionGroupORM,
)
from .sucursal_model import Sucursal, SucursalOperationalStatus
from .inventario import (
    InventarioGeneral,
    InventarioSucursal,
    MovimientoInventario,
    DetalleMovimiento,
)
from .inventario_codigo_correccion import InventarioCodigoCorreccionORM
from .inventario_solicitud_correccion import InventarioSolicitudCorreccionORM
from .inventario_levantamiento import (
    InventarioLevantamientoORM, InventarioLevantamientoReferenciaORM,
    InventarioLevantamientoImportacionORM, InventarioLevantamientoFilaORM,
)
from .inventario_levantamiento_revision import (
    InventarioLevantamientoRevisionORM, InventarioLevantamientoRevisionEvidenciaORM,
)
from .inventario_levantamiento_conciliacion import (
    InventarioLevantamientoResolucionORM, InventarioLevantamientoCierreORM,
)
from .inventario_correccion_decision import (
    InventarioCorreccionLoteORM,
    InventarioCorreccionDecisionORM,
    InventarioCorreccionAjusteORM,
    InventarioCorreccionMaestroAuditORM,
    InventarioCorreccionAltaAuditORM,
)
from .mantenimiento_equipo import FamiliaEquipoORM, FallaMantenimientoORM
from .departamento_model import Departamento
from .formulario_ticket import FormularioTicket, CampoFormulario
from .pm_bitacora import PmBitacoraORM
from .pm_validacion import PmValidacionORM
from .warehouse import (
    WarehouseSourceORM,
    WarehouseFamilyORM,
    WarehouseOperationalRoleORM,
    WarehouseReportTypeORM,
    WarehouseUploadORM,
    WarehouseOperatorORM,
    WarehouseAuditLogORM,
    KpiDesempenoSnapshotORM,
    KpiDesempenoSnapshotRowORM,
    KpiVentasNuevosSociosSnapshotORM,
    KpiVentasNuevosSociosSnapshotRowORM,
    SociosVencidosSnapshotORM,
    SociosVencidosSnapshotRowORM,
    TrackSourceTiendaDailyORM,
    WarehouseCommercialCatalogORM,
    TrackVersionRosterSnapshotORM,
    TrackVersionRosterMemberORM,
)
from .suite_governance import (
    SuiteRegionORM,
    SuiteSucursalRegionAssignmentORM,
    SuiteRegionManagerORM,
)
from .planning_targets import (
    PlanningModelConfigORM,
    PlanningTargetBatchORM,
    PlanningTargetBranchRowORM,
    PlanningTargetAdjustmentORM,
    PlanningTargetApprovalEventORM,
    PlanningOperatorORM,
)
from .marketing import (
    MarketingMonthlyInputORM,
    MarketingReactivationTariffORM,
    MarketingCampaignV2TariffORM,
    MarketingCampaignV2TariffOverrideORM,
    MarketingCampaignV2BlacklistORM,
    MarketingCampaignV2ChannelBindingORM,
    MarketingCampaignV2TemplateORM,
    MarketingCampaignV2ORM,
    MarketingCampaignV2CommercialResultORM,
    MarketingCampaignV2ProviderCampaignORM,
    MarketingCampaignV2RecipientORM,
    MarketingCampaignV2RecipientDispatchExclusionORM,
    MarketingCampaignV2RecipientEvidenceORM,
    MarketingCampaignV2ProviderStatsSnapshotORM,
    MarketingCampaignV2ProviderRecipientObservationORM,
    MarketingReactivationCampaignORM,
    MarketingReactivationCampaignRecipientORM,
    MarketingIventasSyncRunORM,
    MarketingIventasBranchFailureORM,
    MarketingIventasRawPageORM,
    MarketingIventasContactORM,
    MarketingIventasContactTagORM,
    MarketingMetaSyncRunORM,
    MarketingMetaRawPageORM,
    MarketingMetaAdInsightORM,
)
from .marketing_campaign_v2_background_job import (
    MarketingCampaignV2BackgroundJobORM,
    MarketingCampaignV2BackgroundJobEventORM,
)
from .marketing_reactivation_outcome import (
    MarketingReactivationCampaignRecipientOutcomeORM,
)
from .marketing_campaign_delivery import (
    MarketingReactivationCampaignBranchSendORM,
)
from .internal_documents import (
    InternalDocumentCategoryORM,
    InternalDocumentORM,
    InternalDocumentVersionORM,
    InternalDocumentVisibilityORM,
    InternalDocumentLinkORM,
    InternalDocumentAuditLogORM,
    InternalDocumentStatus,
    InternalDocumentVisibilityMode,
    InternalDocumentVisibilityType,
    InternalDocumentLinkEntityType,
    InternalDocumentLinkRole,
    InternalDocumentAuditAction,
    InternalDocumentExternalResourceORM,
    InternalDocumentExternalProvider,
    InternalDocumentExternalResourceKind,
)
from .openings import (
    OpeningAuditAction,
    OpeningAuditLogORM,
    OpeningDependencyType,
    OpeningORM,
    OpeningPhaseORM,
    OpeningPhaseStatus,
    OpeningStatus,
    OpeningTaskCommentORM,
    OpeningTaskDocumentLinkORM,
    OpeningTaskBlockerImpact,
    OpeningTaskBlockerORM,
    OpeningTaskBlockerStatus,
    OpeningTaskBlockerType,
    OpeningTaskDependencyORM,
    OpeningTaskORM,
    OpeningTaskPriority,
    OpeningTaskStatus,
)

from .permissions import (
    PermissionModuleORM,
    PermissionActionORM,
    PermissionRouteMapORM,
)


from .rpa import (
    GascaSmsRequestORM,
    GascaSmsRequestStatus,
)


from .routine_control import (
    RoutineAssignmentEvidenceORM,
    RoutineControlDecisionORM,
    RoutineControlIncidentORM,
    RoutineControlMemberEvidenceORM,
    RoutineControlMemberORM,
    RoutineControlPipelineRunORM,
    RoutineControlProviderRunORM,
)

from .attendance import (
    TrackAttendanceDailyMartORM,
    TrackAttendanceIntervalMartORM,
    WarehouseAttendanceRejectionORM,
    WarehouseAttendanceRunORM,
    WarehouseAttendanceVisitORM,
)

from .system_daily_check import (
    SystemDailyCheckAffectedScope,
    SystemDailyCheckAnswerORM,
    SystemDailyCheckAnswerValue,
    SystemDailyCheckGeneralStatus,
    SystemDailyCheckIssueAttachmentORM,
    SystemDailyCheckIssueORM,
    SystemDailyCheckORM,
    SystemDailyCheckPromptStateORM,
    SystemDailyCheckRolloutBranchORM,
)

from .purchase_requisition import (
    PurchaseRequisitionAttachmentORM,
    PurchaseRequisitionAttachmentType,
    PurchaseRequisitionCategory,
    PurchaseRequisitionEventORM,
    PurchaseRequisitionEventType,
    PurchaseRequisitionFinanceApproverORM,
    PurchaseRequisitionItemORM,
    PurchaseRequisitionNotificationORM,
    PurchaseRequisitionORM,
    PurchaseRequisitionPriority,
    PurchaseRequisitionQuoteFinanceStatus,
    PurchaseRequisitionQuoteORM,
    PurchaseRequisitionReceiptIssueType,
    PurchaseRequisitionReason,
    PurchaseRequisitionStatus,
)

# -------------------------------------------------------------------------------
# EXPORTACIONES: Control de qué modelos estarán disponibles al importar app.models
# -------------------------------------------------------------------------------
__all__ = [
    "Ticket",
    "TicketSucursalAlcanceORM",
    "TicketAttachmentORM",
    "TicketAparatoORM",
    "SupportAttachmentORM",
    "SupportConversationORM",
    "SupportMessageORM",
    "SupportPushDeviceORM",
    "SupportReadMarkORM",
    "UserORM",
    "AuthRefreshSessionORM",
    "GoogleAdsOAuthCredentialORM",
    "GoogleAdsDailyMetricORM",
    "GoogleAdsBranchIdentityMappingORM",
    "GoogleAdsM6CorrectionDecisionORM",
    "GoogleAdsM6CorrectionPromotionORM",
    "GoogleAdsM6CorrectionCaseORM",
    "GoogleAdsM6CorrectionCampaignORM",
    "GoogleAdsM6CorrectionGroupORM",
    "GoogleAdsBranchApprovalVersionORM",
    "GoogleAdsBranchApprovedIdentityORM",
    "Sucursal",
    "InventarioGeneral",
    "InventarioSucursal",
    "InventarioSolicitudCorreccionORM",
    "InventarioCorreccionLoteORM",
    "InventarioCorreccionDecisionORM",
    "InventarioCorreccionAjusteORM",
    "InventarioCorreccionMaestroAuditORM",
    "InventarioCorreccionAltaAuditORM",
    "MovimientoInventario",
    "DetalleMovimiento",
    "FamiliaEquipoORM",
    "FallaMantenimientoORM",
    "Departamento",
    "FormularioTicket",
    "CampoFormulario",
    "PmBitacoraORM",
    "PmValidacionORM",
    "WarehouseSourceORM",
    "WarehouseFamilyORM",
    "WarehouseOperationalRoleORM",
    "WarehouseReportTypeORM",
    "WarehouseUploadORM",
    "WarehouseOperatorORM",
    "WarehouseAuditLogORM",
    "KpiDesempenoSnapshotORM",
    "KpiDesempenoSnapshotRowORM",
    "KpiVentasNuevosSociosSnapshotORM",
    "KpiVentasNuevosSociosSnapshotRowORM",
    "SociosVencidosSnapshotORM",
    "SociosVencidosSnapshotRowORM",
    "TrackSourceTiendaDailyORM",
    "WarehouseCommercialCatalogORM",
    "TrackVersionRosterSnapshotORM",
    "TrackVersionRosterMemberORM",
    "SuiteRegionORM",
    "SuiteSucursalRegionAssignmentORM",
    "SuiteRegionManagerORM",
    "PlanningModelConfigORM",
    "PlanningTargetBatchORM",
    "PlanningTargetBranchRowORM",
    "PlanningTargetAdjustmentORM",
    "PlanningTargetApprovalEventORM",
    "PlanningOperatorORM",
    "MarketingMonthlyInputORM",
    "MarketingReactivationTariffORM",
    "MarketingCampaignV2TariffORM",
    "MarketingCampaignV2TariffOverrideORM",
    "MarketingCampaignV2BlacklistORM",
    "MarketingCampaignV2ChannelBindingORM",
    "MarketingCampaignV2TemplateORM",
    "MarketingCampaignV2ORM",
    "MarketingCampaignV2ProviderCampaignORM",
    "MarketingCampaignV2BackgroundJobORM",
    "MarketingCampaignV2BackgroundJobEventORM",
    "MarketingCampaignV2RecipientORM",
    "MarketingCampaignV2RecipientEvidenceORM",
    "MarketingCampaignV2ProviderStatsSnapshotORM",
    "MarketingCampaignV2ProviderRecipientObservationORM",
    "MarketingReactivationCampaignORM",
    "MarketingReactivationCampaignRecipientORM",
    "MarketingReactivationCampaignRecipientOutcomeORM",
    "MarketingReactivationCampaignBranchSendORM",
    "MarketingIventasSyncRunORM",
    "MarketingIventasRawPageORM",
    "MarketingIventasContactORM",
    "MarketingIventasContactTagORM",
    "MarketingMetaSyncRunORM",
    "MarketingMetaRawPageORM",
    "MarketingMetaAdInsightORM",
    "InternalDocumentCategoryORM",
    "InternalDocumentORM",
    "InternalDocumentVersionORM",
    "InternalDocumentVisibilityORM",
    "InternalDocumentLinkORM",
    "InternalDocumentAuditLogORM",
    "InternalDocumentStatus",
    "InternalDocumentVisibilityMode",
    "InternalDocumentVisibilityType",
    "InternalDocumentLinkEntityType",
    "InternalDocumentLinkRole",
    "InternalDocumentAuditAction",
    "InternalDocumentExternalResourceORM",
    "InternalDocumentExternalProvider",
    "InternalDocumentExternalResourceKind",
    "SucursalOperationalStatus",
    "OpeningAuditAction",
    "OpeningAuditLogORM",
    "OpeningDependencyType",
    "OpeningORM",
    "OpeningPhaseORM",
    "OpeningPhaseStatus",
    "OpeningStatus",
    "OpeningTaskDependencyORM",
    "OpeningTaskDocumentLinkORM",
    "OpeningTaskBlockerImpact",
    "OpeningTaskBlockerORM",
    "OpeningTaskBlockerStatus",
    "OpeningTaskBlockerType",
    "OpeningTaskORM",
    "OpeningTaskPriority",
    "OpeningTaskStatus",
    "OpeningTaskCommentORM",
    "PermissionModuleORM",
    "PermissionActionORM",
    "PermissionRouteMapORM",
    "PermissionGrantORM",
    "PermissionGrantAuditLogORM",
    "RoutineAssignmentEvidenceORM",
    "RoutineControlDecisionORM",
    "RoutineControlIncidentORM",
    "RoutineControlMemberEvidenceORM",
    "RoutineControlMemberORM",
    "RoutineControlPipelineRunORM",
    "RoutineControlProviderRunORM",
    "GascaSmsHealthPulseORM",
    "GascaSmsRequestORM",
    "GascaSmsRequestStatus",
    "TrackAttendanceDailyMartORM",
    "TrackAttendanceIntervalMartORM",
    "WarehouseAttendanceRejectionORM",
    "WarehouseAttendanceRunORM",
    "WarehouseAttendanceVisitORM",
    "SystemDailyCheckAffectedScope",
    "SystemDailyCheckAnswerORM",
    "SystemDailyCheckAnswerValue",
    "SystemDailyCheckGeneralStatus",
    "SystemDailyCheckIssueAttachmentORM",
    "SystemDailyCheckIssueORM",
    "SystemDailyCheckORM",
    "SystemDailyCheckPromptStateORM",
    "SystemDailyCheckRolloutBranchORM",
    "PurchaseRequisitionAttachmentORM",
    "PurchaseRequisitionAttachmentType",
    "PurchaseRequisitionCategory",
    "PurchaseRequisitionEventORM",
    "PurchaseRequisitionEventType",
    "PurchaseRequisitionFinanceApproverORM",
    "PurchaseRequisitionItemORM",
    "PurchaseRequisitionNotificationORM",
    "PurchaseRequisitionORM",
    "PurchaseRequisitionPriority",
    "PurchaseRequisitionQuoteFinanceStatus",
    "PurchaseRequisitionQuoteORM",
    "PurchaseRequisitionReceiptIssueType",
    "PurchaseRequisitionReason",
    "PurchaseRequisitionStatus",
]
