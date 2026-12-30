export interface CampaignV2ExcelPreview {
  name: string;
  purpose: CampaignV2Purpose;
  template_id: number;
  template_name: string;
  sha256: string;
  rows_read: number;
  unique_recipient_count: number;
  blacklist_excluded_count: number;
  contract_pause_exclusions?: { branch: string; reason: string; count: number }[];
  branch_counts: Record<string, number>;
  preview_fingerprint_version: string;
  preview_fingerprint: string;
}

export interface CampaignV2ExcelFrozen {
  campaign_id: number;
  name: string;
  purpose: CampaignV2Purpose;
  source: 'EXCEL_IMPORT';
  recipient_count: number;
  blacklist_excluded_count: number;
  upload_sha256: string;
  frozen_at: string;
}

export type CampaignV2Source =
  | 'EXPIRED_MEMBERS'
  | 'ACTIVE_MEMBERS'
  | 'FUNNEL_PORTFOLIO';

export type CampaignV2IventasCurrentStatus =
  | 'SENT'
  | 'DELIVERED'
  | 'VIEWED'
  | 'FAILED'
  | 'NO_DATA';

export type CampaignV2HistoryDeliveryBucket =
  | 'SENT'
  | 'DELIVERED'
  | 'VIEWED';

export type CampaignV2HistoryOutcome =
  | 'SUCCESSFUL'
  | 'FAILED';

export type CampaignV2HistoryExclusionReason =
  | 'HISTORY_DELIVERY_SENT'
  | 'HISTORY_DELIVERY_DELIVERED'
  | 'HISTORY_DELIVERY_VIEWED'
  | 'HISTORY_OUTCOME_SUCCESSFUL'
  | 'HISTORY_OUTCOME_FAILED'
  | 'HISTORY_BUTTON_INTERACTION';

export type CampaignV2HistoricalTargetingMode = 'INCLUDE' | 'EXCLUDE';
export type CampaignV2HistoricalTargetingMatch = 'ALL' | 'ANY';
export type CampaignV2HistoricalTargetingWindowMode =
  | 'ALL_HISTORY'
  | 'LOOKBACK_DAYS';

export interface CampaignV2HistoricalTargeting {
  mode: CampaignV2HistoricalTargetingMode;
  match: CampaignV2HistoricalTargetingMatch;
  delivery_buckets: CampaignV2HistoryDeliveryBucket[];
  outcomes: CampaignV2HistoryOutcome[];
  button_interacted: boolean;
  lookback_days: number | null;
}

export interface CampaignV2HistoryExclusion {
  delivery_buckets: CampaignV2HistoryDeliveryBucket[];
  outcomes: CampaignV2HistoryOutcome[];
  button_interacted: boolean;
  lookback_days: number | null;
}

export interface CampaignV2HistoricalTargetingOptions {
  modes: CampaignV2HistoricalTargetingMode[];
  matches: CampaignV2HistoricalTargetingMatch[];
  delivery_buckets: CampaignV2HistoryDeliveryBucket[];
  outcomes: CampaignV2HistoryOutcome[];
  button_interaction: boolean;
  window_modes: CampaignV2HistoricalTargetingWindowMode[];
  legacy_history_exclusion_supported: boolean;
}

export interface CampaignV2HistoryDiagnostics {
  before_history_filter_count: number;
  history_excluded_count: number;
  after_history_filter_count: number;
  excluded_by_delivery_bucket: Partial<Record<CampaignV2HistoryDeliveryBucket, number>>;
  excluded_by_outcome: Partial<Record<CampaignV2HistoryOutcome, number>>;
  excluded_by_button_interaction: number;
}

export interface CampaignV2HistoryEvaluationMetadata {
  observed_before: string | null;
  observed_after: string | null;
}

export type CampaignV2AudienceFamily =
  | 'DOMICILIADO'
  | 'TRIMESTRAL'
  | 'CONVENIO'
  | 'SEMESTRE'
  | 'ESTUDIANTE';

export type CampaignV2ObservedFamily =
  | CampaignV2AudienceFamily
  | 'MES'
  | 'OUT_OF_SEGMENT';

export type CampaignV2NonSelectableClassification =
  | 'MES'
  | 'OUT_OF_SEGMENT'
  | 'UNCLASSIFIED';

export type CampaignV2Purpose =
  | 'NEW_SALE'
  | 'REACTIVATION'
  | 'ACTIVE_MEMBERS'
  | 'UNCLASSIFIED';

export type CampaignV2PreviewBucket =
  | 'RECIPIENTS'
  | 'INVALID_PHONE'
  | 'DUPLICATES'
  | 'OUT_OF_SEGMENT'
  | 'UNCLASSIFIED'
  | 'FAMILY'
  | 'CURRENT_STATUS_BLOCKED'
  | 'BLACKLIST'
  | 'HISTORY_EXCLUDED'
  | 'HISTORY_INCLUDED'
  | 'FUNNEL_CANDIDATES'
  | 'FUNNEL_BUYER_EXCLUDED'
  | 'ACTIVE_MEMBER_SUPPRESSION';

export interface CampaignV2Scope {
  is_global: boolean;
  can_manage_dispatch_config?: boolean;
  allowed_sucursal_keys: string[] | null;
}

export type CampaignV2AudienceFilterKey =
  | 'audience_families'
  | 'expiration_date_from'
  | 'expiration_date_to'
  | 'adeudo_min'
  | 'adeudo_max'
  | 'tarifa'
  | 'categoria_tarifa'
  | 'funnel_month'
  | 'funnel_cutoff_date';

export interface CampaignV2SourceFilterContract {
  required: CampaignV2AudienceFilterKey[];
  not_applicable: CampaignV2AudienceFilterKey[];
  cutoff_policy?: string;
}

export interface CampaignV2CommercialSegment { key: string; label: string; }
export interface CampaignV2CommercialTariff { tariff_key: string; segment: string; }

export interface CampaignV2OptionsResponse {
  commercial_segments?: { memberships: CampaignV2CommercialSegment[]; special: CampaignV2CommercialSegment[] };
  sources: CampaignV2Source[];
  source_filters?: Partial<Record<CampaignV2Source, CampaignV2SourceFilterContract>>;
  selectable_audience_families: CampaignV2AudienceFamily[];
  non_selectable_classifications: CampaignV2NonSelectableClassification[];
  purposes: CampaignV2Purpose[];
  historical_targeting?: CampaignV2HistoricalTargetingOptions;
  iventas_current_statuses?: CampaignV2IventasCurrentStatus[];
  tariff_categories: string[];
  scope: CampaignV2Scope;
  branch_options?: string[];
}

export interface CampaignV2AudienceDefinitionRequest {
  source: CampaignV2Source;
  audience_families?: CampaignV2AudienceFamily[];
  commercial_segments?: string[];
  tariff_keys?: string[];
  expiration_date_from?: string;
  expiration_date_to?: string;
  adeudo_min?: string;
  adeudo_max?: string;
  selected_sucursal_keys?: string[];
  excluded_sucursal_keys?: string[];
  funnel_month?: string;
  funnel_cutoff_date?: string;
  history_exclusion?: CampaignV2HistoryExclusion;
  historical_targeting?: CampaignV2HistoricalTargeting;
  iventas_current_statuses?: CampaignV2IventasCurrentStatus[];
}

export interface CampaignV2PreviewDetailRequest
  extends CampaignV2AudienceDefinitionRequest {
  bucket: CampaignV2PreviewBucket;
  audience_family?: CampaignV2ObservedFamily;
  page: number;
  page_size: number;
}

export interface CampaignV2FreezeRequest
  extends CampaignV2AudienceDefinitionRequest {
  name: string;
  purpose: CampaignV2Purpose;
  expected_preview_fingerprint: string;
}

export interface CampaignV2SourceMetadata {
  expired_storage?: string;
  expiration_date_from?: string;
  expiration_date_to?: string;
  current_status_activos_snapshot_id?: number | null;
  current_status_activos_cutoff_date?: string | null;
  activos_snapshot_id?: number | null;
  activos_cutoff_date?: string | null;
  activos_captured_at?: string | null;
  snapshot_kind?: string | null;
  funnel_month?: string | null;
  funnel_cutoff_date?: string | null;
  iventas_sync_run_id?: number | null;
  active_members_snapshot_id?: number | null;
  active_members_cutoff_date?: string | null;
  active_members_snapshot_kind?: string | null;
  active_members_captured_at?: string | null;
  funnel_scope?: Record<string, unknown> | null;
  history_evaluation?: CampaignV2HistoryEvaluationMetadata | null;
  [key: string]:
    | string
    | number
    | boolean
    | null
    | string[]
    | number[]
    | CampaignV2HistoryEvaluationMetadata
    | Record<string, unknown>
    | undefined;
}

export interface CampaignV2PreviewFilters {
  source: CampaignV2Source;
  audience_families?: CampaignV2AudienceFamily[];
  commercial_segments?: string[];
  tariff_keys?: string[];
  allowed_sucursal_keys: string[] | null;
  expiration_date_from?: string;
  expiration_date_to?: string;
  adeudo_min?: string;
  adeudo_max?: string;
  selected_sucursal_keys?: string[];
  excluded_sucursal_keys?: string[];
  funnel_month?: string;
  funnel_cutoff_date?: string;
  history_exclusion?: CampaignV2HistoryExclusion;
  historical_targeting?: CampaignV2HistoricalTargeting;
  iventas_current_statuses?: CampaignV2IventasCurrentStatus[];
}

export interface CampaignV2PreviewSummary {
  segment_counts?: Record<string, number>;
  universe_count: number;
  scoped_count: number;
  current_status_counts: Record<string, number>;
  current_status_blocked_count: number;
  blacklist_excluded_count?: number;
  filtered_count: number;
  family_counts: Partial<Record<CampaignV2ObservedFamily, number>>;
  unclassified_family_count: number;
  out_of_segment_count: number;
  invalid_phone_count: number;
  duplicate_count: number;
  unique_recipient_count: number;
  funnel_candidate_count?: number;
  funnel_buyer_excluded_count?: number;
  active_member_suppression_count?: number;
  before_history_filter_count?: number;
  history_matched_count?: number;
  history_not_matched_count?: number;
  history_included_count?: number;
  history_excluded_count?: number;
  after_history_filter_count?: number;
  matched_by_delivery_bucket?: Partial<Record<CampaignV2HistoryDeliveryBucket, number>>;
  matched_by_outcome?: Partial<Record<CampaignV2HistoryOutcome, number>>;
  matched_by_button_interaction?: number;
  excluded_by_delivery_bucket?: Partial<Record<CampaignV2HistoryDeliveryBucket, number>>;
  excluded_by_outcome?: Partial<Record<CampaignV2HistoryOutcome, number>>;
  excluded_by_button_interaction?: number;
}

export interface CampaignV2BlacklistSummary {
  total: number;
  latest_created_at: string | null;
}

export interface CampaignV2BlacklistImportResult {
  filename: string;
  rows_read: number;
  valid_unique: number;
  added: number;
  already_existing: number;
  duplicates_in_file: number;
  invalid: number;
  blacklist_total: number;
  latest_created_at: string | null;
}

export interface CampaignV2RecipientDimension {
  label: string;
  count: number;
}

export interface CampaignV2PreviewResponse extends CampaignV2PreviewSummary {
  source: CampaignV2Source;
  source_metadata: CampaignV2SourceMetadata;
  filters: CampaignV2PreviewFilters;
  recipient_dimensions?: {
    branches: CampaignV2RecipientDimension[];
    families: CampaignV2RecipientDimension[];
  };
  preview_fingerprint_version: string;
  preview_fingerprint: string;
}

export interface CampaignV2SourceReference {
  type: string;
  id: number | null;
  snapshot_id: number | null;
}

export interface CampaignV2PreviewDetailRow {
  source: CampaignV2Source;
  source_ref_type?: string;
  source_ref_id?: number | null;
  source_snapshot_id?: number | null;
  phone_raw?: string | null;
  phone_mx10?: string | null;
  member_id?: string | null;
  member_pin?: string | null;
  member_name?: string | null;
  sucursal?: string | null;
  sucursal_key?: string | null;
  tarifa_raw?: string | null;
  tarifa_key?: string | null;
  categoria_tarifa?: string | null;
  audience_family?: CampaignV2ObservedFamily | null;
  fecha_vencimiento?: string | null;
  current_status?: string | null;
  inclusion_reason?: string | null;
  conflict_fields?: string[];
  evidence_count?: number;
  evidence?: string[] | CampaignV2PreviewDetailRow[];
  source_references?: CampaignV2SourceReference[];
  history_exclusion_reasons?: string[];
  history_matched?: boolean;
  history_decision?: 'INCLUDED' | 'EXCLUDED';
  history_reasons?: string[];
}

export interface CampaignV2PreviewDetailResponse {
  source: CampaignV2Source;
  source_metadata: CampaignV2SourceMetadata;
  filters: CampaignV2PreviewFilters;
  bucket: CampaignV2PreviewBucket;
  audience_family: CampaignV2ObservedFamily | null;
  total: number;
  page: number;
  page_size: number;
  pages: number;
  rows: CampaignV2PreviewDetailRow[];
}

export interface CampaignV2FreezeResponse {
  campaign_id: number;
  name: string;
  purpose: CampaignV2Purpose;
  source: CampaignV2Source;
  frozen_at: string;
  recipient_count: number;
  preview_fingerprint_version: string;
  preview_fingerprint: string;
  preview: CampaignV2PreviewSummary & {
    source: CampaignV2Source;
    source_metadata: CampaignV2SourceMetadata;
    filters: CampaignV2PreviewFilters;
  };
}

export interface CampaignV2Pagination<T> {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  rows: T[];
}

export interface CampaignV2CampaignSummary {
  id: number;
  name: string;
  purpose: CampaignV2Purpose;
  source: CampaignV2Source | 'EXCEL_IMPORT';
  source_campaign_id: number | null;
  frozen_at: string;
  created_at: string;
  created_by_user_id: number | null;
  recipient_count: number;
  cobranza_dispatch_started?: boolean;
  cobranza_pilot_branch?: string | null;
  preview_fingerprint: string | null;
  preview_fingerprint_version: string | null;
}

export interface CampaignV2FrozenPreviewIdentity {
  fingerprint?: string | null;
  fingerprint_version?: string | null;
  summary?: CampaignV2PreviewSummary;
}

export interface CampaignV2AudienceDefinition {
  schema_version?: number;
  filters: CampaignV2PreviewFilters;
  source_metadata: CampaignV2SourceMetadata;
  preview: CampaignV2FrozenPreviewIdentity;
}

export type CampaignV2CommercialAttributionStatus =
  | 'READY'
  | 'NOT_ATTRIBUTABLE'
  | 'NOT_SUBMITTED'
  | 'UNSUPPORTED_MULTICHILD_OR_UNSENT'
  | 'NO_PROVIDER_SNAPSHOT'
  | 'NO_CANONICAL_VENTA_TOTAL'
  | 'BATCH_SCOPE_TOO_LARGE';

export interface CampaignV2CommercialAttributionSummary {
  campaign_id: number;
  status: CampaignV2CommercialAttributionStatus;
  buyers_attributed: number | null;
  transactions_attributed: number | null;
  revenue_attributed_mxn: string | null;
}

export interface CampaignV2CommercialAttributionBatchResponse {
  rows: CampaignV2CommercialAttributionSummary[];
}

export interface CampaignV2CommercialAttribution {
  campaign_id: number;
  rule: 'SUCCESSFUL_PROVIDER_SEND_AND_LATER_MEMBERSHIP_PAYMENT';
  source: 'VENTA_TOTAL_CANONICAL';
  status: CampaignV2CommercialAttributionStatus;
  buyers_attributed: number | null;
  transactions_attributed: number | null;
  revenue_attributed_mxn: string | null;
  submitted_at_local?: string;
  provider_snapshot_id?: number;
  venta_total_snapshot_id?: number;
  venta_total_cutoff?: string;
  coverage?: 'LATEST_CANONICAL_WITHIN_SEND_MONTH';
  successful_recipient_count?: number;
}

export interface CampaignV2CampaignDetail extends CampaignV2CampaignSummary {
  updated_at: string;
  audience_definition: CampaignV2AudienceDefinition;
}

export interface CampaignV2DispatchTemplate {
  id: number;
  provider: string;
  template_name: string;
  label: string;
  is_active: boolean;
  purposes: CampaignV2Purpose[];
  variables: Record<string, string>;
  compatible_channel_ids: string[];
  managed_upload?: boolean;
  metadata: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface CampaignV2DispatchTemplatesResponse {
  rows: CampaignV2DispatchTemplate[];
}

export interface CampaignV2ChannelBinding {
  id: number;
  provider: string;
  sucursal_id: number;
  sucursal_canon: string;
  provider_channel_id: string;
  is_active: boolean;
  is_default: boolean;
  metadata: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface CampaignV2CatalogBranch {
  sucursal_id: number;
  sucursal_canon: string;
  track_label: string;
}

export interface CampaignV2ChannelBindingsResponse {
  rows: CampaignV2ChannelBinding[];
}

export interface CampaignV2CatalogBranchesResponse {
  rows: CampaignV2CatalogBranch[];
}

export interface CampaignV2TemplateConfigRequest {
  provider: 'IVENTAS';
  template_name: string;
  label: string;
  purposes: CampaignV2Purpose[];
  variables: Record<string, string>;
  compatible_channel_ids: string[];
  is_active: boolean;
  metadata: Record<string, unknown>;
}

export interface CampaignV2ChannelBindingRequest {
  provider: 'IVENTAS';
  sucursal_id: number;
  provider_channel_id: string;
  is_active: boolean;
  is_default: boolean;
  metadata: Record<string, unknown>;
}

export interface CampaignV2BudgetRateRevision {
  revision_id: number;
  template_id: number;
  provider_channel_id: string;
  unit_cost_mxn: string;
  valid_from: string;
  source_reference: string;
  created_at: string;
}

export interface CampaignV2BudgetRatesResponse {
  rows: CampaignV2BudgetRateRevision[];
}

export interface CampaignV2BudgetRateRequest {
  template_id: number;
  provider_channel_id: string;
  unit_cost_mxn: string;
  source_reference: string;
}

export interface CampaignV2BudgetBatch {
  sucursal_canon: string;
  channel_id: string | null;
  recipients: number;
  revision_id: number | null;
  unit_cost_mxn: string | null;
  source_reference: string | null;
  estimated_mxn: string | null;
}

export interface CampaignV2BranchDiagnosticRow {
  recipient_id: number;
  kind: 'AMBIGUOUS_EVIDENCE' | 'MISSING_EVIDENCE' | 'SINGLE_EVIDENCE_RESOLVABLE' | 'UNMAPPED_BRANCH_ALIAS';
  branch_keys: string[];
  existing_exclusion_reason: string | null;
}

export interface CampaignV2BranchReview {
  campaign_id: number;
  review_fingerprint: string;
  unresolved_count: number;
  counts: Record<string, number>;
  candidate_count: number;
  already_excluded_count: number;
  conflict_count: number;
  new_exclusions: number;
  requires_bulk_confirmation: boolean;
  can_apply: boolean;
  page: number;
  page_size: number;
  rows: CampaignV2BranchDiagnosticRow[];
}

export interface CampaignV2PreviousContactReview {
  campaign_id: number;
  source_campaign_ids: number[];
  matched: number;
  review_fingerprint: string;
  source_breakdown: Array<{
    source_campaign_id: number;
    submitted_contacts: number;
    overlap_contacts: number;
    unique_assigned: number;
    unconfirmed_batches_count: number;
    unconfirmed_contacts_count: number;
  }>;
  unconfirmed_batches: Array<{
    source_campaign_id: number;
    child_id: number;
    status: string;
    error_code: string;
    recipient_count: number;
  }>;
  new_exclusions: number;
  already_excluded_count: number;
  conflict_count: number;
  can_apply: boolean;
}

export interface CampaignV2PreparationApplyResponse {
  campaign_id: number;
  added: number;
  already_present: number;
}

export interface CampaignV2PreparationApplyRequest {
  expected_fingerprint: string;
  expected_count: number;
  allow_bulk: boolean;
}

export interface CampaignV2QuotaPolicyRevision {
  revision_id: number;
  provider_channel_id: string;
  portfolio_key: string;
  account_key: string;
  phone_alias: string;
  nominal_channel_limit: number | null;
  operational_channel_cap: number | null;
  operational_portfolio_cap: number | null;
  reset_timezone: string;
  valid_from: string;
  source_reference: string;
}

export interface CampaignV2QuotaAttestation {
  attestation_id: number;
  scope_kind: 'CHANNEL' | 'PORTFOLIO';
  scope_key: string;
  remaining_messages: number;
  observed_at: string;
  expires_at: string;
  window_ends_at: string;
  source_reference: string;
}

export interface CampaignV2QaManualRecipient {
  name: string;
  phone: string;
}

export interface CampaignV2QaManualBaseRequest {
  name: string;
  purpose: CampaignV2Purpose;
  sucursal_id: number;
  provider_channel_id: string;
  recipients: [CampaignV2QaManualRecipient];
}

export interface CampaignV2QaManualPreview {
  name: string;
  purpose: CampaignV2Purpose;
  source: 'QA_MANUAL';
  sucursal_id: number;
  sucursal_canon: string;
  track_label: string;
  provider_channel_id: string;
  channel_binding_id: number;
  recipient_count: 1;
  recipient_name: string;
  recipient_phone_masked: string;
  preview_fingerprint_version: string;
  preview_fingerprint: string;
  provider_send_enabled: false;
  is_dispatch_authorized: false;
}

export interface CampaignV2QaManualFreezeRequest extends CampaignV2QaManualBaseRequest {
  expected_preview_fingerprint: string;
  expected_channel_binding_id: number;
  confirm_freeze: true;
}

export interface CampaignV2QaManualFrozen {
  campaign_id: number;
  name: string;
  purpose: CampaignV2Purpose;
  source: 'QA_MANUAL';
  sucursal_id: number;
  sucursal_canon: string;
  recipient_count: 1;
  frozen_at: string;
  preview_fingerprint_version: string;
  preview_fingerprint: string;
  provider_channel_id: string;
  channel_binding_id: number;
  provider_send_enabled: false;
  is_dispatch_authorized: false;
}

export type CampaignV2PortfolioReviewState =
  | 'PENDING' | 'WITHDRAWN' | 'DECLARED_UNVERIFIED'
  | 'DOCUMENTED_UNVERIFIED' | 'REVIEW_REQUIRED';

export type CampaignV2PortfolioReviewFlag =
  | 'MISSING_PORTFOLIO_CATALOG'
  | 'HISTORICAL_BUSINESS_CHANGE'
  | 'WABA_CROSS_BUSINESS'
  | 'MULTIPLE_DEFAULT_BRANCH'
  | 'OPERATOR_ONLY'
  | 'WABA_NOT_RECORDED';

export interface CampaignV2PortfolioReviewRow {
  sucursal_id: number;
  sucursal_canon: string;
  provider_channel_id: string;
  business_id: string | null;
  waba_id: string | null;
  evidence_kind: CampaignV2ChannelPortfolioEvidenceKind | null;
  source_reference: string | null;
  revision_id: number | null;
  review_state: CampaignV2PortfolioReviewState;
  flags: CampaignV2PortfolioReviewFlag[];
  revision_count: number;
  api_verified: false;
}

export interface CampaignV2PortfolioReviewResponse {
  rows: CampaignV2PortfolioReviewRow[];
  summary: {
    total_channels: number;
    candidate_businesses: number;
    pending: number;
    withdrawn: number;
    declared_unverified: number;
    documented_unverified: number;
    review_required: number;
    api_verified: 0;
  };
  basis: 'OPERATOR_DOCUMENTARY_EVIDENCE_ONLY';
  meta_verification_available: false;
}

export type CampaignV2ChannelPortfolioEvidenceKind =
  | 'OPERATOR_STATEMENT' | 'META_DOCUMENT' | 'IVENTAS_CONFIRMATION';

export interface CampaignV2ChannelPortfolioEvidence {
  revision_id: number;
  provider_channel_id: string;
  business_id: string | null;
  waba_id: string | null;
  state: 'DECLARED' | 'WITHDRAWN';
  evidence_kind: CampaignV2ChannelPortfolioEvidenceKind;
  source_reference: string;
  created_by_user_id: number;
  created_at: string;
  api_verified: false;
}

export interface CampaignV2ChannelPortfolioEvidenceRequest {
  provider_channel_id: string;
  business_id: string | null;
  waba_id: string | null;
  state: 'DECLARED' | 'WITHDRAWN';
  evidence_kind: CampaignV2ChannelPortfolioEvidenceKind;
  source_reference: string;
  expected_revision_id: number | null;
}

export interface CampaignV2ChannelPortfolioEvidenceResponse {
  rows: CampaignV2ChannelPortfolioEvidence[];
  history: CampaignV2ChannelPortfolioEvidence[];
  history_is_limited: boolean;
}

export interface CampaignV2PortfolioReference {
  revision_id: number;
  business_id: string;
  display_name: string | null;
  app_id: string | null;
  source_reference: string;
  created_by_user_id: number;
  created_at: string;
  verification_status: 'UNVERIFIED';
  verified_channel_count: 0;
}

export interface CampaignV2PortfolioReferenceRequest {
  business_id: string;
  display_name: string | null;
  app_id: string | null;
  source_reference: string;
}

export interface CampaignV2PortfolioReferencesResponse {
  rows: CampaignV2PortfolioReference[];
}

export interface CampaignV2QuotaEvidence {
  policies: CampaignV2QuotaPolicyRevision[];
  attestations: CampaignV2QuotaAttestation[];
}

export interface CampaignV2QuotaPolicyRequest {
  provider_channel_id: string;
  portfolio_key: string;
  account_key: string;
  phone_alias: string;
  nominal_channel_limit: number | null;
  operational_channel_cap: number;
  operational_portfolio_cap: number;
  reset_timezone: string;
  source_reference: string;
}

export interface CampaignV2QuotaAttestationRequest {
  scope_kind: 'CHANNEL' | 'PORTFOLIO';
  scope_key: string;
  observed_at: string;
  expires_at: string;
  window_ends_at: string;
  remaining_messages: number;
  source_reference: string;
}

export interface CampaignV2PreflightQuota {
  basis: 'OPERATOR_ATTESTED_NOT_META_VERIFIED' | 'SUITE_OPERATOR_ROLLING_24H_V1' | 'SUITE_BRANCH_EXCEPTION_CAPS_V1' | 'SUITE_BRANCH_EXCEPTION_CAPS_V2';
  status: 'REVIEWABLE' | 'INCOMPLETE';
  send_authorized: false;
  as_of: string;
  reviewed_recipients: number;
  hold_recommended_recipients: number;
  portfolio_demands: Array<{
    portfolio_key: string;
    recipients: number;
    attested_remaining: number | null;
    operational_cap?: number | null;
    suite_attempted?: number;
    suite_reserved?: number;
  }>;
  batches: Array<{
    sucursal_canon: string;
    provider_channel_id: string | null;
    portfolio_key: string | null;
    account_key: string | null;
    phone_alias: string | null;
    reset_timezone: string | null;
    reported_nominal_channel_limit: number | null;
    operator_channel_cap?: number | null;
    operator_portfolio_cap?: number | null;
    policy_revision_id?: number | null;
    suite_channel_attempted?: number;
    suite_portfolio_attempted?: number;
    suite_channel_reserved?: number;
    suite_portfolio_reserved?: number;
    channel_remaining: number | null;
    portfolio_remaining: number | null;
    channel_evidence_id: number | null;
    portfolio_evidence_id: number | null;
    recipients: number;
    recommendation: 'REVIEW_HOLD' | 'CAPACITY_REVIEWED';
    blocking_reason: string | null;
    restriction_kind?: 'CHANNEL_250_ROLLING_24H' | 'CHANNEL_10000_ROLLING_24H' | 'NO_SUITE_DAILY_QUOTA';
  }>;
}

export interface CampaignV2ApprovalManifestBatch {
  sucursal_canon: string;
  provider_channel_id: string | null;
  recipients: number;
  planned_status: 'READY' | 'HELD';
  hold_reason: string | null;
}

export interface CampaignV2ApprovalManifest {
  version: string;
  quote_fingerprint: string;
  send_authorized: false;
  batches: CampaignV2ApprovalManifestBatch[];
}

export interface CampaignV2GovernedApproval {
  approval_id: number;
  campaign_id: number;
  dispatch_fingerprint: string;
  approved_recipients: number;
  approved_estimated_mxn: string | null;
  approved_estimated_usd: string | null;
  currency: 'USD' | 'MXN';
  approved_at: string;
  expires_at: string;
  status: 'EXPIRED' | 'RESERVED_NOT_DISPATCHED';
  manifest: CampaignV2ApprovalManifest;
}
export interface CampaignV2GovernedApprovalState {
  approval: CampaignV2GovernedApproval | null;
  send_authorized: false;
}
export interface CampaignV2GovernedApprovalRequest {
  template_id: number;
  expected_dispatch_fingerprint: string;
  expected_quote_fingerprint: string;
  expected_recipients: number;
  pricing_currency: 'USD';
  held_sucursal_canons: string[];
  held_source_references: Record<string,string>;
}
export interface CampaignV2GovernedApprovalCreated {
  approval_id: number;
  campaign_id: number;
  dispatch_fingerprint: string;
  quote_fingerprint: string;
  approved_recipients: number;
  approved_estimated_mxn: string | null;
  approved_estimated_usd: string | null;
  currency: 'USD' | 'MXN';
  expires_at: string;
  ready_batches: number;
  held_batches: number;
  status: string;
  send_authorized: false;
}
export interface CampaignV2GovernedMaterialize {
  campaign_id: number;
  approval_id: number;
  provider_children: number;
  ready_batches: number;
  held_batches: number;
  status: 'PREPARED_NO_SEND' | 'ALREADY_PREPARED';
  send_authorized: false;
}
export interface CampaignV2GovernedExecutionReview {
  approval: null;
  execution: null;
  send_authorized: false;
}
export interface CampaignV2GovernedExecutionReviewReady {
  approval_id: number;
  manifest_digest: string;
  manifest: CampaignV2ApprovalManifest;
  execution: { execution_id: number; status: string; last_child_id: number | null } | null;
  expires_at: string;
  send_authorized: false;
}
export interface CampaignV2GovernedAuthorizeRequest {
  approval_id: number;
  expected_manifest_digest: string;
  expected_ready_recipients: number;
  confirm_dispatch: true;
}
export interface CampaignV2GovernedAuthorizedResponse {
  execution_id: number;
  approval_id: number;
  campaign_id: number;
  manifest_digest: string;
  ready_recipients: number;
  status: 'AUTHORIZED';
  provider_calls: 0;
}
export interface CampaignV2GovernedExecuteRequest {
  execution_id: number;
  child_id: number;
  expected_manifest_digest: string;
  operator_password: string;
}
export interface CampaignV2GovernedExecuteResult {
  execution_id: number;
  campaign_id: number;
  child_id: number;
  status: string;
  execution_status: string;
  error_code: string | null;
  next_child_requires_fresh_validation: true;
}
export interface CampaignV2GovernedMonitorChild {
  child_id: number;
  sucursal_canon: string;
  provider_channel_id: string;
  recipient_count: number;
  status: string;
  provider_campaign_id: string | null;
  error_code: string | null;
  needs_manual_review: boolean;
  send_authorized: false;
}
export interface CampaignV2GovernedMonitor {
  campaign_id: number;
  as_of: string;
  basis: string;
  status: string;
  next_manual_action: string;
  send_authorized: false;
  may_auto_retry: false;
  may_auto_release_held: false;
  approval: {
    id: number;
    expires_at: string;
    expired: boolean;
    dispatch_fingerprint: string;
    manifest_digest: string;
  } | null;
  execution: {
    id: number;
    status: string;
    last_child_id: number | null;
    expires_at: string;
  } | null;
  quota: {basis: string; all_current: boolean};
  children_count: number;
  children_by_status: Record<string, number>;
  children: CampaignV2GovernedMonitorChild[];
}

export interface CampaignV2AutomaticUsdBudget {
  quote_fingerprint: string;
  status: 'COMPLETE' | 'INCOMPLETE';
  currency: 'USD';
  basis: 'AUTOMATIC_MAXIMUM_IF_ALL_RECIPIENTS_DELIVERED';
  billable_basis: 'PROVIDER_CONFIRMED_DELIVERED';
  rate_version: string;
  unit_cost_usd: string;
  sendable_recipients: number;
  unassigned_recipients: number;
  maximum_estimated_usd: string;
  batches: Array<{
    sucursal_canon: string;
    channel_id: string;
    recipients: number;
    maximum_estimated_usd: string;
  }>;
}

export interface CampaignV2PreflightBudget {
  status: 'COMPLETE' | 'INCOMPLETE';
  currency: 'MXN';
  basis: 'MANUAL_OPERATOR_RATE_NOT_PROVIDER_QUOTE';
  quote_fingerprint: string;
  as_of: string;
  sendable_recipients: number;
  priced_recipients: number;
  unassigned_recipients: number;
  missing_rate_channels: Array<{sucursal_canon: string; recipient_count: number}>;
  priced_subtotal_mxn: string;
  total_estimated_mxn: string | null;
  batches: CampaignV2BudgetBatch[];
}

export interface CampaignV2PreflightBatch {
  sucursal_id: number;
  sucursal_canon: string;
  track_label: string;
  channel_binding_id: number | null;
  provider_channel_id: string | null;
  send_via_sucursal_canon?: string;
  template_id: number;
  template_name: string;
  recipient_count: number;
  blocked_reasons: string[];
  ready: boolean;
}

export type CampaignV2SubmitStatus =
  | 'NOT_STARTED'
  | 'READY'
  | 'SUBMITTING'
  | 'SUBMITTED'
  | 'PROVIDER_ERROR'
  | 'RECONCILIATION_REQUIRED'
  | 'HELD'
  | 'SCHEDULED'
  | 'RETRY_ELIGIBLE'
  | 'RETRY_EXHAUSTED'
  | 'PARTIAL';

export interface CampaignV2SubmitBatch {
  child_id: number;
  sucursal_id: number;
  sucursal_canon: string;
  send_via_sucursal_canon?: string | null;
  provider_channel_id: string;
  template_name: string;
  recipient_count: number;
  status: string;
  provider_campaign_id: string | null;
  provider_deduplicated: boolean | null;
  error_code: string | null;
  support_ref: string | null;
}

export interface CampaignV2FailedRecoveryPreview {
  source_campaign_id: number;
  source_child_ids: number[];
  candidate_fingerprint: string;
  recipient_count: number;
  branches: Array<{
    child_id: number;
    sucursal_canon: string;
    provider_channel_id: string;
    template_name: string;
    recipient_count: number;
    error_code: string;
    support_ref: string;
  }>;
  template_provider_verification: 'UNVERIFIED';
  provider_requests: 0;
  send_authorized: false;
}

export interface CampaignV2FailedRecoveryFrozen {
  derived_campaign_id: number;
  source_campaign_id: number;
  source_child_ids: number[];
  recipient_count: number;
  status: 'FROZEN';
  created: boolean;
  provider_requests: 0;
  send_authorized: false;
}

export interface CampaignV2BatchSummary {
  accepted_batches: number;
  accepted_recipients: number;
  confirmed_rejected_batches: number;
  confirmed_rejected_recipients: number;
  uncertain_batches: number;
  uncertain_recipients: number;
  unattempted_batches: number;
  unattempted_recipients: number;
  other_rejected_batches: number;
  can_create_failed_recovery: boolean;
  provider_template_verification: 'UNVERIFIED';
  delivery_confirmed: false;
}

export interface CampaignV2SubmitState {
  enabled: boolean;
  can_send: boolean;
  status: CampaignV2SubmitStatus;
  has_provider_campaigns: boolean;
  batches: CampaignV2SubmitBatch[];
  summary?: CampaignV2BatchSummary;
}

export interface CampaignV2SubmitResponse {
  campaign_id: number;
  dispatch_fingerprint: string;
  status: CampaignV2SubmitStatus;
  all_submitted: boolean;
  stopped_after_child_id: number | null;
  batches: CampaignV2SubmitBatch[];
}

export interface CampaignV2PreflightResponse {
  campaign_id: number;
  campaign_name: string;
  campaign_purpose: CampaignV2Purpose;
  provider: string;
  mode: 'IMMEDIATE';
  frozen_count: number;
  suppressed: {
    blacklist: number;
    campaign_exclusions: number;
  };
  sendable_count: number;
  template: {
    id: number;
    template_name: string;
  } | null;
  batches: CampaignV2PreflightBatch[];
  blocked: {
    missing_branch: number;
    missing_channel: number;
    missing_required_variable: number;
    invalid_phone: number;
    template_channel_mismatch: number;
  };
  provider_campaign_count: number;
  dispatch_fingerprint_version: string;
  dispatch_fingerprint: string;
  ready: boolean;
  submission: CampaignV2SubmitState;
  budget?: CampaignV2PreflightBudget;
  budget_usd?: CampaignV2AutomaticUsdBudget;
  quota?: CampaignV2PreflightQuota;
}

export type CampaignV2RecipientProviderStatusCode =
  | 'NO_SNAPSHOT'
  | 'NO_PROVIDER_STATUS'
  | 'FAILED'
  | 'SUCCESSFUL'
  | 'SENT'
  | 'DELIVERED'
  | 'VIEWED';

export type CampaignV2FollowupStatus = Exclude<
  CampaignV2RecipientProviderStatusCode, 'NO_SNAPSHOT'
>;

export interface CampaignV2FollowupPreview {
  source_campaign_id: number;
  source_campaign_name: string;
  source_snapshot_id: number;
  source_snapshot_fetched_at: string | null;
  source_snapshot_fingerprint: string;
  selected_statuses: CampaignV2FollowupStatus[];
  match_mode: 'ANY';
  source_recipient_count: number;
  status_counts: Record<CampaignV2FollowupStatus, number>;
  candidate_count: number;
  preview_fingerprint_version: string;
  preview_fingerprint: string;
  read_only: true;
  campaign_created: false;
  send_authorized: false;
  sendable_count: null;
  next_action: string;
}

export interface CampaignV2FollowupFrozen {
  derived_campaign_id: number;
  source_campaign_id: number;
  source_snapshot_id: number;
  source_preview_fingerprint: string;
  selected_statuses: CampaignV2FollowupStatus[];
  recipient_count: number;
  status: 'FROZEN_FOLLOWUP';
  send_authorized: false;
  quota_reserved: false;
  dispatch_locked: true;
  provider_calls: 0;
  next_action: string;
}

export interface CampaignV2RecipientProviderStatus {
  status: CampaignV2RecipientProviderStatusCode;
  snapshot_id: number | null;
  observed_at: string | null;
  outcome: 'SUCCESSFUL' | 'FAILED' | null;
  delivery_bucket: 'SENT' | 'DELIVERED' | 'VIEWED' | null;
  button_labels: string[];
}

export interface CampaignV2RecipientSummary {
  id: number;
  phone_mx10: string;
  source: CampaignV2Source;
  member_id: string | null;
  member_pin: string | null;
  member_name: string | null;
  sucursal: string | null;
  tarifa_raw: string | null;
  categoria_tarifa: string | null;
  audience_family: CampaignV2ObservedFamily | null;
  fecha_vencimiento_date: string | null;
  inclusion_reason: string | null;
  conflict_fields: string[];
  evidence_count: number;
  // Disponible en la lista paginada; el detalle de evidencia conserva su contrato.
  provider_status?: CampaignV2RecipientProviderStatus;
}

export interface CampaignV2RecipientEvidence {
  id: number;
  evidence_order: number;
  source: CampaignV2Source;
  phone_raw: string | null;
  phone_mx10: string;
  socios_vencidos_cartera_id: number | null;
  socios_activos_snapshot_row_id: number | null;
  socios_activos_snapshot_id: number | null;
  member_id: string | null;
  member_pin: string | null;
  member_name: string | null;
  sucursal: string | null;
  sucursal_key: string | null;
  tarifa_raw: string | null;
  tarifa_key: string | null;
  categoria_tarifa: string | null;
  audience_family: CampaignV2ObservedFamily | null;
  fecha_vencimiento_date: string | null;
  current_status: string | null;
  evidence: string[];
  created_at: string;
}

export interface CampaignV2RecipientDetail extends CampaignV2RecipientSummary {
  evidence: CampaignV2RecipientEvidence[];
}

export type CampaignV2CampaignPage = CampaignV2Pagination<CampaignV2CampaignSummary>;
export interface CampaignV2RecipientStatusSummary {
  total_recipients: number;
  has_snapshot: boolean;
  counts: Record<CampaignV2RecipientProviderStatusCode, number>;
}

export type CampaignV2RecipientPage = CampaignV2Pagination<CampaignV2RecipientSummary> & {
  status_summary: CampaignV2RecipientStatusSummary;
};

export interface CampaignV2CampaignQuery {
  page: number;
  page_size: number;
  purpose?: CampaignV2Purpose;
  source?: CampaignV2Source;
  include_qa?: boolean;
}

export interface CampaignV2TariffClassificationRequest {
  categoria_tarifa: string;
  audience_family: CampaignV2ObservedFamily;
}

export interface CampaignV2UnclassifiedTariffRow {
  tarifa_raw: string;
  tarifa_key: string;
  source: CampaignV2Source;
  row_count: number;
}

export interface CampaignV2UnclassifiedTariffsResponse {
  source: CampaignV2Source;
  source_metadata: CampaignV2SourceMetadata;
  filters: {
    source: CampaignV2Source;
    expiration_date_from?: string;
    expiration_date_to?: string;
  };
  total_unique_tariffs: number;
  total_unclassified_rows: number;
  unkeyed_row_count: number;
  rows: CampaignV2UnclassifiedTariffRow[];
}

export interface CampaignV2TariffClassificationResult {
  id: number;
  tarifa_key: string;
  tarifa_raw: string;
  categoria_tarifa: string;
  audience_family: CampaignV2ObservedFamily;
  created_by_user_id: number | null;
  updated_by_user_id: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  created: boolean;
}

export interface CampaignV2ErrorResponse {
  status?: string;
  message?: string;
}

export type CampaignV2ReportingSnapshotStatus =
  | 'WITH_SNAPSHOT'
  | 'WITHOUT_SNAPSHOT';

export interface CampaignV2ReportingNormalized {
  successful: number;
  failed: number;
  sent: number;
  delivered: number;
  viewed: number;
  reach_count: number;
}

export interface CampaignV2ReportingRates {
  successful_rate: number | null;
  reach_rate: number | null;
  read_rate: number | null;
  failure_rate: number | null;
}

export interface CampaignV2ReportingCoverage {
  matched_recipient_count: number;
  unmatched_provider_count?: number;
  frozen_recipient_without_provider_status_count: number;
  status_coverage_rate: number | null;
}

export interface CampaignV2ReportingProviderRaw {
  successful: number;
  failed: number;
  sent: number;
  delivered: number;
  viewed: number;
  answered?: number;
  interaction_groups?: number;
  interaction_items?: number;
}

export interface CampaignV2ReportingCost {
  status: string;
  currency: string | null;
  total: number | null;
}

export interface CampaignV2ReportingObservation {
  snapshot_id: number | null;
  latest_observed_at: string | null;
  analytics_status: string | null;
  fingerprint?: string | null;
}

export interface CampaignV2ReportingCampaignIdentity {
  id: number;
  name: string;
  purpose: CampaignV2Purpose;
  source: CampaignV2Source;
  provider: string;
  provider_campaign_id: string | null;
  frozen_at: string;
}

export interface CampaignV2ReportingButtonGroup {
  label: string;
  unique_recipient_count: number;
  raw_item_count: number | null;
}

export interface CampaignV2ReportingInteractions {
  unique_button_recipients?: number;
  button_interaction_recipient_exposures?: number;
  button_groups?: CampaignV2ReportingButtonGroup[];
  responders_aggregate: number | null;
  responders_campaigns_with_value?: number;
  free_text_aggregate: number | null;
  free_text_campaigns_with_value?: number;
}

export interface CampaignV2ReportingScope {
  is_global: boolean;
  allowed_sucursal_keys: string[] | null;
}

export interface CampaignV2ReportingDimensions {
  scope: CampaignV2ReportingScope;
  branches: Array<{ value: string; recipient_count: number }>;
  audience_families: Array<{ value: string; recipient_count: number }>;
}

export interface CampaignV2ReportingEvolutionPoint {
  snapshot_id: number;
  observed_at: string;
  normalized: CampaignV2ReportingNormalized;
  provider_raw: Pick<
    CampaignV2ReportingProviderRaw,
    'successful' | 'failed' | 'sent' | 'delivered' | 'viewed'
  >;
  coverage: Pick<
    CampaignV2ReportingCoverage,
    'matched_recipient_count' | 'unmatched_provider_count'
  >;
}

export interface CampaignV2IndividualReport {
  campaign: CampaignV2ReportingCampaignIdentity;
  observation: CampaignV2ReportingObservation;
  audience: {
    total_recipients: number;
  };
  normalized: CampaignV2ReportingNormalized;
  rates: CampaignV2ReportingRates;
  coverage: CampaignV2ReportingCoverage;
  provider_raw: CampaignV2ReportingProviderRaw | null;
  interactions: CampaignV2ReportingInteractions;
  cost: CampaignV2ReportingCost;
  dimensions: CampaignV2ReportingDimensions;
  evolution: CampaignV2ReportingEvolutionPoint[];
}

export interface CampaignV2ConsolidatedCampaignRow {
  campaign: CampaignV2ReportingCampaignIdentity;
  observation: CampaignV2ReportingObservation;
  audience: {
    total_recipients: number;
  };
  normalized: CampaignV2ReportingNormalized;
  rates: CampaignV2ReportingRates;
  coverage: CampaignV2ReportingCoverage;
  provider_raw: CampaignV2ReportingProviderRaw | null;
  interactions: CampaignV2ReportingInteractions;
  cost: CampaignV2ReportingCost;
}

export interface CampaignV2ConsolidatedSummary {
  campaign_count: number;
  campaigns_with_snapshot: number;
  campaigns_without_snapshot: number;
  total_recipients: number;
  normalized: CampaignV2ReportingNormalized;
  rates: CampaignV2ReportingRates;
  coverage: CampaignV2ReportingCoverage;
  provider_raw: CampaignV2ReportingProviderRaw;
  interactions: CampaignV2ReportingInteractions;
  cost: CampaignV2ReportingCost;
}

export interface CampaignV2ReportingBreakdownRow {
  value: string;
  recipient_exposures: number;
  successful: number;
  failed: number;
  sent: number;
  delivered: number;
  viewed: number;
  reach_count: number;
  button_interaction_recipient_exposures: number;
  rates: CampaignV2ReportingRates;
  coverage: Omit<CampaignV2ReportingCoverage, 'unmatched_provider_count'>;
}

export interface CampaignV2ReportingFilters {
  observed_from?: string | null;
  observed_to?: string | null;
  purpose?: CampaignV2Purpose | null;
  source?: CampaignV2Source | null;
  provider?: string | null;
  snapshot_status?: CampaignV2ReportingSnapshotStatus | null;
}

export interface CampaignV2ConsolidatedReport {
  filters: {
    observed_from: string | null;
    observed_to: string | null;
    purpose: CampaignV2Purpose | null;
    source: CampaignV2Source | null;
    provider: string | null;
    snapshot_status: CampaignV2ReportingSnapshotStatus | null;
  };
  summary: CampaignV2ConsolidatedSummary;
  campaigns: CampaignV2ConsolidatedCampaignRow[];
  breakdowns: {
    branches: CampaignV2ReportingBreakdownRow[];
    audience_families: CampaignV2ReportingBreakdownRow[];
  };
}


/** Manual, audited iVentas inventory attestation; never a send authorization. */
export interface CampaignV2TemplateEvidenceResult {
  id: number;
  campaign_id: number;
  template_id: number;
  template_name: string;
  accepted_channel_ids: string[];
  inventory_sha256: string;
  observed_at: string;
  expires_at: string;
  source: 'OPERATOR_ATTESTED_IVENTAS_EXPORT';
  provider_api_verified: false;
  send_authorized: false;
  quota_reserved: false;
}
export interface CampaignV2TemplateProbeRow {
  channel_id: string;
  sender: string;
  origins: string[];
  qa_campaign_id: number | null;
  result: 'PENDIENTE' | 'VALIDADA' | 'INVALIDADA' | 'ACEPTADA POR IVENTAS' | 'RECHAZADA' | 'INCIERTA';
  recorded_acceptance: string;
  evidence_current: boolean;
  evidence_expires_at: string | null;
  rejection_source?: 'COMMERCIAL_REJECTION' | null;
  rejection_campaign_id?: number | null;
  certification_source?: 'QA_MANUAL' | 'COMMERCIAL_DELIVERY' | null;
  certification_campaign_id?: number | null;
  certification_snapshot_id?: number | null;
  certification_observed_at?: string | null;
  stale: boolean;
  child_id: number | null;
  provider_campaign_id: string | null;
  error_code: string | null;
  attempted_at: string | null;
  actor_user_id: number | null;
  recipient_phone_masked: string | null;
  delivery_status: string;
}

export interface CampaignV2TemplateProbeMatrix {
  campaign_id: number;
  template_id: number;
  template_name: string;
  rows: CampaignV2TemplateProbeRow[];
  sends_started: false;
  commercial_dispatch_authorized: false;
}

/** M1 — envío efectivo por child, no por fecha de snapshot. Sin teléfonos. */
export interface CampaignV2PerformanceReport {
  period: { from: string; to: string; timezone: string; basis: string };
  source: string;
  campaign_count: number;
  summary: {
    lots: number;
    lots_with_snapshot: number;
    lots_without_snapshot: number;
    lots_with_recipient_mismatch: number;
    recipient_count: number;
    successful: number;
    failed: number;
    sent: number;
    delivered: number;
    viewed: number;
    unique_successful_phones: number;
    repeated_successful_phones: number;
    evidence_status: 'COMPLETE' | 'INCOMPLETE';
    estimated_delivered_usd: string;
    estimated_delivery_count: number;
  };
  frequency: { once: number; twice: number; three: number; four_plus: number };
  cost: {
    currency: 'USD';
    status: 'INDICATIVE_ONLY';
    rate_version: string;
    unit_cost_usd: string;
    estimated_delivered_usd: string;
    actual_billed_usd: null;
    basis: string;
  };
  campaigns: Array<{
    campaign_id: number;
    name: string;
    lots: number;
    lots_with_snapshot: number;
    lots_without_snapshot: number;
    recipient_count: number;
    successful: number;
    failed: number;
    sent: number;
    delivered: number;
    viewed: number;
    unique_successful_phones: number;
    repeated_successful_phones: number;
    evidence_status: 'COMPLETE' | 'INCOMPLETE';
    estimated_delivered_usd: string;
  }>;
  branches: Array<{
    sucursal_canon: string;
    lots: number;
    lots_with_snapshot: number;
    lots_without_snapshot: number;
    recipient_count: number;
    successful: number;
    failed: number;
    sent: number;
    delivered: number;
    viewed: number;
    unique_successful_phones: number;
    repeated_successful_phones: number;
    evidence_status: 'COMPLETE' | 'INCOMPLETE';
    estimated_delivered_usd: string;
  }>;
  caveats: string[];
}

export type IventasTemplateCategory = 'MARKETING' | 'UTILITY';
export type IventasTemplateUploadStatus = 'QUEUED' | 'RUNNING' | 'FINISHED' | 'SUBMITTED' | 'EXISTS' | 'ERROR'
  | 'VERIFY' | 'IN_REVIEW' | 'APPROVED' | 'REJECTED';

export interface IventasTemplateUploadTarget {
  sucursal_id: number;
  sucursal_canon: string;
  provider_channel_id: string;
}

export interface IventasTemplateUpload {
  id: number;
  requested_by_user_id: number | null;
  created_at: string;
  status: IventasTemplateUploadStatus;
  name: string;
  category: IventasTemplateCategory;
  branches: (IventasTemplateUploadTarget & { status: IventasTemplateUploadStatus; detail?: string })[];
}

export interface IventasTemplateUploadsResponse {
  enabled: boolean;
  targets: IventasTemplateUploadTarget[];
  rows: IventasTemplateUpload[];
}
