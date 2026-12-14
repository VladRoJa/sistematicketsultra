// frontend\src\app\services\track.service.ts


import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from 'src/environments/environment';

export type TrackGenerationMode = 'manual_preview' | 'official_closed_day';

export interface TrackPipelineRequest {
  track_date: string;
  generation_mode: TrackGenerationMode;
}

export interface TrackPipelineResult {
  status: string;
  track_date: string;
  generation_mode: TrackGenerationMode;
  refresh_dates: Record<string, string>;
  raw_ingestion: unknown;
  source_refresh_results: unknown;
  mart_refresh_result: {
    status: string;
    track_date: string;
    generation_mode: TrackGenerationMode;
    rows_inserted: number;
  };
}

export interface TrackPipelineResponse {
  status: 'ok' | 'error';
  result?: TrackPipelineResult;
  message?: string;
  detail?: string;
}

export interface TrackResolvedVersion {
  id: number;
  version_type: string;
  status: string;
  generated_at_utc: string | null;
  started_at_utc: string | null;
  finished_at_utc: string | null;
}



export interface TrackForecastBranchOption {
  sucursal_canon: string;
  track_label: string;
  display_order?: number | null;
  sucursal_id?: number | null;
}

export interface TrackForecastBranchesResponse {
  status: string;
  items: TrackForecastBranchOption[];
  message?: string;
  detail?: string;
}

export type TrackVentaTotalForecastScope = 'national' | 'branch';

export type TrackVentaTotalGoalStatus = 'pending' | 'partial' | 'available';

export interface TrackVentaTotalForecastResolvedVersion {
  id: number;
  version_type: string;
  status: string;
  generated_at_utc: string | null;
  started_at_utc: string | null;
  finished_at_utc: string | null;
}

export interface TrackVentaTotalForecastHistoryWindow {
  start: string;
  end_exclusive: string;
}

export interface TrackVentaTotalForecastHistoryCoverage {
  months_count: number;
  first_month: string | null;
  last_month: string | null;
  confidence: string;
}

export interface TrackVentaTotalForecastDataQuality {
  goal_status: TrackVentaTotalGoalStatus;
  goal_status_message: string | null;
  history_coverage: TrackVentaTotalForecastHistoryCoverage;
  branch_projection_quality_issue: TrackVentaTotalForecastBranchHistoryWarning | null;
}

export interface TrackVentaTotalForecastHistoricalCurve {
  source: TrackVentaTotalForecastScope;
  historical_months: number;
  historical_month_total: number;
  historical_mtd_total: number;
  historical_remaining_total: number;
  historical_progress_pct: number | null;
  distinct_days: number;
  confidence: string;
}

export interface TrackVentaTotalForecastSameDayHistoryItem {
  year: number;
  business_month: string | null;
  mtd_total: number;
  month_total: number;
  remaining_total: number;
  progress_pct: number | null;
  mtd_days: number;
  month_days: number;
  gap_current_vs_mtd: number | null;
  gap_current_vs_mtd_pct: number | null;
}

export interface TrackVentaTotalForecastSameDayHistoryAverage {
  mtd_total: number | null;
  month_total: number | null;
  gap_current_vs_average_mtd: number | null;
  gap_current_vs_average_mtd_pct: number | null;
}

export interface TrackVentaTotalForecastSameDayHistoryCurrent {
  year: number;
  mtd_total: number;
  projected_close: number | null;
  historical_progress_pct: number | null;
  trend_factor: number | null;
}

export interface TrackVentaTotalForecastSameDayHistory {
  source: TrackVentaTotalForecastScope;
  branch: string | null;
  target_month: string;
  cutoff_day: number;
  historical_years: number;
  confidence: string;
  average: TrackVentaTotalForecastSameDayHistoryAverage;
  current: TrackVentaTotalForecastSameDayHistoryCurrent;
  items: TrackVentaTotalForecastSameDayHistoryItem[];
}

export interface TrackVentaTotalForecastExecutiveStatus {
  level: 'warning' | 'neutral' | 'danger' | 'success';
  code:
    | 'insufficient_branch_history'
    | 'no_projection'
    | 'below_weighted_goal'
    | 'slightly_below_weighted_goal'
    | 'above_weighted_goal'
    | 'near_weighted_goal'
    | 'projection_without_trend_factor'
    | 'well_below_historical_pace'
    | 'below_historical_pace'
    | 'near_historical_pace'
    | 'above_historical_pace';
  title: string;
  message: string;
  primary_metric_label: string;
  primary_metric_value: number | null;
  primary_metric_unit: 'MXN';
}

export interface TrackVentaTotalForecastExplanationComponents {
  cutoff_day: number;
  real_mtd: number;
  historical_progress_pct: number | null;
  historical_expected_mtd: number | null;
  trend_factor: number | null;
  projected_close: number | null;
}

export interface TrackVentaTotalForecastExplanation {
  formula_key: 'real_mtd_divided_by_historical_progress_pct' | 'source_aligned_income';
  formula: string;
  plain_text: string;
  components: TrackVentaTotalForecastExplanationComponents;
}

export interface TrackVentaTotalForecastInfoWarning {
  code: 'goal_pending';
  severity: 'info';
  message: string;
}

export interface TrackVentaTotalForecastStandardWarning {
  code:
    | 'preview_operativo'
    | 'goal_partial'
    | 'canonical_cutoff_missing'
    | 'low_comparable_history';
  severity: 'warning';
  message: string;
}

export interface TrackVentaTotalForecastBranchHistoryWarningThresholds {
  min_historical_months: number;
  min_historical_mtd_total: number;
  max_trend_factor: number;
}

export interface TrackVentaTotalForecastBranchHistoryWarning {
  code: 'insufficient_branch_history' | 'incomplete_income_sources';
  severity: 'warning';
  message: string;
  reasons: string[];
  thresholds?: TrackVentaTotalForecastBranchHistoryWarningThresholds;
}

export type TrackVentaTotalForecastWarning =
  | TrackVentaTotalForecastInfoWarning
  | TrackVentaTotalForecastStandardWarning
  | TrackVentaTotalForecastBranchHistoryWarning;

export interface TrackVentaTotalForecastCanonicalCutoff {
  snapshot_id: number;
  business_date: string | null;
  aggregate_rows: number;
  first_sale_date: string | null;
  last_sale_date: string | null;
  branches: number;
}

export interface TrackVentaTotalForecastCutoff {
  track_date: string;
  target_month: string;
  cutoff_day: number;
  generation_mode: TrackGenerationMode;
  is_official_forecast: boolean;
  basis: 'official_closed_day' | 'preview_operativo';
  canonical_cutoff: TrackVentaTotalForecastCanonicalCutoff | null;
  message: string;
}

export interface TrackVentaTotalForecastBranchDriverQualityIssue {
  code: 'insufficient_branch_history' | 'incomplete_income_sources';
  severity: 'warning';
  message: string;
  reasons: string[];
  thresholds?: TrackVentaTotalForecastBranchHistoryWarningThresholds;
}

export interface TrackVentaTotalForecastBranchDriverItem {
  sucursal_canon: string;
  track_label: string;
  display_order: number | null;
  real_mtd: number;
  real_base_mtd: number;
  real_agregadora_mtd: number;
  historical_months: number;
  historical_expected_mtd: number | null;
  historical_expected_month_total: number | null;
  historical_progress_pct: number | null;
  gap_vs_historical_expected: number | null;
  gap_vs_historical_expected_pct: number | null;
  trend_factor: number | null;
  projected_close: number | null;
  confidence: 'alta' | 'media' | 'baja' | 'sin_historia';
  projection_quality_issue: TrackVentaTotalForecastBranchDriverQualityIssue | null;
  impact_share_pct: number;
}

export interface TrackVentaTotalForecastBranchDriversHistoryWindow {
  start: string;
  end_exclusive: string;
}

export interface TrackVentaTotalForecastBranchDriversNotApplicable {
  status: 'not_applicable';
  scope: 'branch';
  metric: 'real_mtd_vs_historical_expected_mtd';
  items: [];
}

export interface TrackVentaTotalForecastBranchDriversEmpty {
  status: 'empty';
  scope: 'national';
  metric: 'real_mtd_vs_historical_expected_mtd';
  items: [];
}

export interface TrackVentaTotalForecastBranchDriversResult {
  status: 'ok';
  scope: 'national';
  metric: 'real_mtd_vs_historical_expected_mtd';
  target_month: string;
  cutoff_day: number;
  history_window: TrackVentaTotalForecastBranchDriversHistoryWindow;
  items_count: number;
  negative_gap_total: number;
  items: TrackVentaTotalForecastBranchDriverItem[];
}

export type TrackVentaTotalForecastBranchDrivers =
  | TrackVentaTotalForecastBranchDriversNotApplicable
  | TrackVentaTotalForecastBranchDriversEmpty
  | TrackVentaTotalForecastBranchDriversResult;

export interface TrackVentaTotalForecastCohortHistoryMonth {
  business_month: string;
  month_total: number;
  mtd_total: number;
  remaining_total: number;
}

export interface TrackVentaTotalForecastCohortHistoryWindow {
  start: string;
  end_exclusive: string;
}

export interface TrackVentaTotalForecastCohortQualityThresholds {
  min_historical_months: number;
  min_historical_expected_mtd: number;
  max_trend_factor: number;
}

export interface TrackVentaTotalForecastCohortQualityIssue {
  code: 'insufficient_cohort_history';
  severity: 'warning';
  message: string;
  reasons: string[];
  thresholds: TrackVentaTotalForecastCohortQualityThresholds;
}

export interface TrackVentaTotalForecastCohortTotalQualityIssue {
  code: 'partial_cohort_history' | 'incomplete_income_sources';
  severity: 'warning';
  message: string;
  reasons: string[];
}

export interface TrackVentaTotalForecastCohortComponentItem {
  cohort_key: 'legacy_21' | 'new_gyms';
  label: string;
  branches_count: number;
  branches: string[];
  real_mtd: number;
  real_base_mtd: number;
  real_agregadora_mtd: number;
  historical_months: number;
  historical_expected_mtd: number | null;
  historical_expected_remaining: number | null;
  historical_expected_month_total: number | null;
  historical_progress_pct: number | null;
  trend_factor: number | null;
  gap_vs_expected_mtd: number | null;
  gap_vs_expected_mtd_pct: number | null;
  projected_close: number | null;
  projected_close_experimental: number | null;
  confidence: 'alta' | 'media' | 'baja' | 'sin_historia';
  projection_quality_issue: TrackVentaTotalForecastCohortQualityIssue | null;
  history_months: TrackVentaTotalForecastCohortHistoryMonth[];
}

export interface TrackVentaTotalForecastCohortTotalItem {
  cohort_key: 'total_ultra';
  label: string;
  branches_count: number;
  branches: string[];
  real_mtd: number;
  real_base_mtd: number;
  real_agregadora_mtd: number;
  historical_months: null;
  historical_expected_mtd: number;
  historical_expected_remaining: number;
  historical_expected_month_total: number;
  historical_progress_pct: number | null;
  trend_factor: number | null;
  gap_vs_expected_mtd: number | null;
  gap_vs_expected_mtd_pct: number | null;
  projected_close: number | null;
  projected_close_experimental: number | null;
  confidence: 'mixta';
  projection_quality_issue: TrackVentaTotalForecastCohortTotalQualityIssue | null;
  history_months: [];
}

export type TrackVentaTotalForecastCohortItem =
  | TrackVentaTotalForecastCohortComponentItem
  | TrackVentaTotalForecastCohortTotalItem;

export interface TrackVentaTotalForecastCohortForecastNotApplicable {
  status: 'not_applicable';
  method: 'legacy_21_plus_new_gyms';
  scope: 'branch';
  items: [];
}

export interface TrackVentaTotalForecastCohortForecastEmpty {
  status: 'empty';
  method: 'legacy_21_plus_new_gyms';
  scope: 'national';
  items: [];
}

export interface TrackVentaTotalForecastCohortForecastResult {
  status: 'ok';
  method: 'legacy_21_plus_new_gyms';
  scope: 'national';
  target_month: string;
  cutoff_day: number;
  history_window: TrackVentaTotalForecastCohortHistoryWindow;
  items: TrackVentaTotalForecastCohortItem[];
}

export type TrackVentaTotalForecastCohortForecast =
  | TrackVentaTotalForecastCohortForecastNotApplicable
  | TrackVentaTotalForecastCohortForecastEmpty
  | TrackVentaTotalForecastCohortForecastResult;

export interface TrackVentaTotalForecastAnchoredSeasonalSample {
  year: number;
  business_month: string;
  previous_month: string;
  previous_total: number;
  month_total: number;
  factor: number;
}

export interface TrackVentaTotalForecastAnchoredCumulativeSample {
  year: number;
  business_month: string;
  mtd_total: number;
  month_total: number;
  cumulative_pct: number;
}

export interface TrackVentaTotalForecastAnchoredQualityIssue {
  code: 'insufficient_anchor_history';
  severity: 'warning';
  message: string;
  reasons: string[];
}

export interface TrackVentaTotalForecastAnchoredTotalQualityIssue {
  code: 'partial_anchor_history';
  severity: 'warning';
  message: string;
}

export interface TrackVentaTotalForecastAnchoredLegacyItem {
  cohort_key: 'legacy_21';
  label: string;
  branches_count: number;
  branches: string[];
  current_base_mtd: number;
  current_agregadora_mtd: number;
  current_total_mtd: number;
  previous_base_total: number | null;
  previous_agregadora_total: number | null;
  previous_closed_total: number | null;
  seasonal_factor: number | null;
  seasonal_factor_applied: number | null;
  seasonal_factor_source: 'same_month_historical_factor';
  seasonal_years: number;
  expected_cumulative_pct: number | null;
  expected_cumulative_method: 'same_month_history';
  cumulative_years: number;
  expected_close_before_cutoff: number | null;
  expected_mtd_at_cutoff: number | null;
  expected_remaining: number | null;
  gap_vs_expected_mtd: number | null;
  gap_vs_expected_mtd_pct: number | null;
  projected_close: number | null;
  confidence: 'alta' | 'media';
  projection_quality_issue: TrackVentaTotalForecastAnchoredQualityIssue | null;
  seasonal_samples: TrackVentaTotalForecastAnchoredSeasonalSample[];
  cumulative_samples: TrackVentaTotalForecastAnchoredCumulativeSample[];
}

export interface TrackVentaTotalForecastAnchoredNewGymsItem {
  cohort_key: 'new_gyms';
  label: string;
  branches_count: number;
  branches: string[];
  current_base_mtd: number;
  current_agregadora_mtd: number;
  current_total_mtd: number;
  previous_base_total: number | null;
  previous_agregadora_total: number | null;
  previous_closed_total: number | null;
  seasonal_factor: number | null;
  seasonal_factor_applied: 1;
  seasonal_factor_source: 'previous_close_no_seasonal_factor';
  seasonal_years: number;
  expected_cumulative_pct: number | null;
  expected_cumulative_method: 'recent_available_history';
  cumulative_years: number;
  expected_close_before_cutoff: number | null;
  expected_mtd_at_cutoff: number | null;
  expected_remaining: number | null;
  gap_vs_expected_mtd: number | null;
  gap_vs_expected_mtd_pct: number | null;
  projected_close: number | null;
  confidence: 'media' | 'baja';
  projection_quality_issue: TrackVentaTotalForecastAnchoredQualityIssue | null;
  seasonal_samples: TrackVentaTotalForecastAnchoredSeasonalSample[];
  cumulative_samples: TrackVentaTotalForecastAnchoredCumulativeSample[];
}

export interface TrackVentaTotalForecastAnchoredTotalItem {
  cohort_key: 'total_ultra';
  label: string;
  branches_count: number;
  branches: string[];
  current_base_mtd: number;
  current_agregadora_mtd: number;
  current_total_mtd: number;
  previous_base_total: number;
  previous_agregadora_total: number;
  previous_closed_total: number;
  seasonal_factor: null;
  seasonal_factor_applied: null;
  seasonal_factor_source: 'sum_of_cohorts';
  seasonal_years: null;
  expected_cumulative_pct: null;
  expected_cumulative_method: 'sum_of_cohorts';
  cumulative_years: null;
  expected_close_before_cutoff: number;
  expected_mtd_at_cutoff: number;
  expected_remaining: number;
  gap_vs_expected_mtd: number;
  gap_vs_expected_mtd_pct: number | null;
  projected_close: number | null;
  confidence: 'mixta';
  projection_quality_issue: TrackVentaTotalForecastAnchoredTotalQualityIssue | null;
  seasonal_samples: [];
  cumulative_samples: [];
}

export type TrackVentaTotalForecastAnchoredItem =
  | TrackVentaTotalForecastAnchoredLegacyItem
  | TrackVentaTotalForecastAnchoredNewGymsItem
  | TrackVentaTotalForecastAnchoredTotalItem;

export interface TrackVentaTotalForecastAnchoredRemainingForecastNotApplicable {
  status: 'not_applicable';
  method: 'previous_close_plus_expected_remaining';
  scope: 'branch';
  items: [];
}

export interface TrackVentaTotalForecastAnchoredRemainingForecastEmpty {
  status: 'empty';
  method: 'previous_close_plus_expected_remaining';
  scope: 'national';
  items: [];
}

export interface TrackVentaTotalForecastAnchoredRemainingForecastResult {
  status: 'ok';
  method: 'previous_close_plus_expected_remaining';
  scope: 'national';
  target_month: string;
  cutoff_day: number;
  previous_month: string;
  previous_month_end: string;
  items: TrackVentaTotalForecastAnchoredItem[];
}

export type TrackVentaTotalForecastAnchoredRemainingForecast =
  | TrackVentaTotalForecastAnchoredRemainingForecastNotApplicable
  | TrackVentaTotalForecastAnchoredRemainingForecastEmpty
  | TrackVentaTotalForecastAnchoredRemainingForecastResult;

export interface TrackVentaTotalForecastSummary {
  real_mtd: number;
  real_base_mtd: number;
  real_agregadora_mtd: number;
  goal_month: number | null;
  historical_expected_mtd: number | null;
  historical_expected_remaining: number | null;
  historical_expected_month_total: number | null;
  historical_expected_mtd_aggregate: number;
  historical_expected_remaining_aggregate: number;
  historical_expected_month_total_aggregate: number;
  historical_progress_pct: number | null;
  trend_factor_raw: number | null;
  projected_close: number | null;
  weighted_goal_mtd: number | null;
  gap_vs_weighted_goal: number | null;
  gap_vs_weighted_goal_pct: number | null;
  status_vs_goal: string | null;
  confidence: string;
}

export interface TrackVentaTotalForecastMetadata {
  track_date: string;
  target_month: string;
  generation_mode: TrackGenerationMode;
  track_daily_version_id: number;
  scope: TrackVentaTotalForecastScope;
  branch: string | null;
  selected_branches_count: number;
  excluded_branches: string[];
  history_window: TrackVentaTotalForecastHistoryWindow;
  resolved_version: TrackVentaTotalForecastResolvedVersion;
}

export interface TrackVentaTotalForecastResponse {
  status: 'ok' | 'error';
  metadata?: TrackVentaTotalForecastMetadata;
  data_quality?: TrackVentaTotalForecastDataQuality;
  summary?: TrackVentaTotalForecastSummary;
  historical_curve?: TrackVentaTotalForecastHistoricalCurve;
  same_day_history?: TrackVentaTotalForecastSameDayHistory;
  executive_status?: TrackVentaTotalForecastExecutiveStatus;
  forecast_explanation?: TrackVentaTotalForecastExplanation;
  warnings?: TrackVentaTotalForecastWarning[];
  forecast_cutoff?: TrackVentaTotalForecastCutoff;
  branch_drivers?: TrackVentaTotalForecastBranchDrivers;
  cohort_forecast?: TrackVentaTotalForecastCohortForecast;
  anchored_remaining_forecast?: TrackVentaTotalForecastAnchoredRemainingForecast;
  message?: string;
  detail?: string;
}

export interface TrackDailyMartRow {
  track_daily_version_id?: number | null;
  track_date: string;
  generation_mode: TrackGenerationMode;
  sucursal_canon: string;
  target_month: string | null;
  m2_sin_circulaciones: number | null;
  usuarios_inicio_mes: number | null;
  proyeccion_usuarios_cierre_mes: number | null;
  meta_faycgo_mes: number | null;
  meta_clientes_nuevos_mes: number | null;
  meta_reactivaciones_mes: number | null;
  meta_bajas_mes: number | null;
  meta_nuevos_domiciliados_mes: number | null;
  meta_arpu_mes: number | null;
  meta_venta_tienda_mes: number | null;
  venta_tienda_real_mtd: number | null;
  source_business_date_tienda: string | null;
  source_snapshot_id_tienda: number | null;
  usuarios_activos_actual: number | null;
  socios_wellhub_eq?: number | null;
  socios_totalpass_eq?: number | null;
  socios_agregadoras_eq?: number | null;
  socios_totales_eq?: number | null;
  ocupacion_total_eq?: number | null;
  equivalentes_presentados?: Record<string, number | null>;
  equivalentes_decimales?: Record<string, string | null>;
  equivalentes_total_corte?: string | null;
  equivalentes_ocupacion_corte?: string | null;
  equivalentes_total_arrastrado?: boolean;
  equivalentes_ocupacion_arrastrada?: boolean;
  equivalentes_ocupacion_numerador?: string | null;
  equivalentes_ocupacion_m2?: string | null;
  reactivaciones_real_mtd: number | null;
  bajas_reales_mtd: number | null;
  ingreso_real_base_mtd: number | null;
  ingreso_real_agregadora_mtd: number | null;
  ingreso_real_mtd: number | null;
  clientes_nuevos_real_mtd: number | null;
  nuevos_domiciliados_real_mtd: number | null;
  source_business_date_desempeno: string | null;
  source_business_date_ingresos: string | null;
  source_business_date_agregadoras?: string | null;
  source_business_date_nuevos: string | null;
  source_business_date_domiciliados: string | null;
  source_snapshot_id_desempeno: number | null;
  source_snapshot_id_ingresos: number | null;
  source_snapshot_id_nuevos: number | null;
  source_snapshot_id_domiciliados: number | null;
}

export interface TrackDailyMartResponse {
  status: 'ok' | 'error';
  track_date?: string;
  generation_mode?: TrackGenerationMode;
  resolved_version?: TrackResolvedVersion | null;
  equivalencias_estado?: 'completo' | 'incompleto' | 'parcial_tarifa_historica' | 'sin_corte';
  equivalencias_corte?: string | null;
  equivalencias_snapshot_id_wellhub?: number | null;
  equivalencias_snapshot_id_totalpass?: number | null;
  total_rows?: number;
  rows?: TrackDailyMartRow[];
  message?: string;
  detail?: string;
}

export type TrackCanonicalCloseStatus =
  | 'pending'
  | 'running'
  | 'success'
  | 'failed'
  | 'replaced';

export interface TrackCanonicalCloseVersion {
  id: number;
  track_date: string;
  version_type: 'cierre_canonico';
  status: TrackCanonicalCloseStatus;
  is_current: boolean;
  base_version_id: number | null;
  replaces_version_id: number | null;
  retry_count: number;
  requested_by: string | null;
  trigger_source: string;
  error_message: string | null;
  generated_at_utc: string | null;
  started_at_utc: string | null;
  finished_at_utc: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface TrackCanonicalCloseRequestVersion {
  id: number;
  version_type: 'cierre_canonico';
  status: TrackCanonicalCloseStatus;
  is_current: boolean;
  base_version_id: number | null;
  replaces_version_id: number | null;
  retry_count: number;
  requested_by: string | null;
  trigger_source: string;
}

export interface TrackCanonicalCloseRequestResponse {
  status: 'accepted' | 'not_ready' | 'error';
  track_date?: string;
  request?: TrackCanonicalCloseRequestVersion;
  agregadoras_readiness?: Record<string, unknown>;
  message?: string;
  detail?: string;
}

export interface TrackCanonicalCloseStatusResponse {
  status: 'ok' | 'error';
  track_date?: string;
  current_close?: TrackCanonicalCloseVersion | null;
  latest_attempt?: TrackCanonicalCloseVersion | null;
  has_active_request?: boolean;
  can_request_close?: boolean;
  message?: string;
  detail?: string;
}


export interface TrackAgregadorasIntegrationRequest {
  track_date: string;
  requested_by?: string;
  trigger_source?: string;
}

export interface TrackAgregadorasIntegrationResult {
  status: string;
  track_date: string;
  generation_mode: string;
  requested_by: string;
  trigger_source: string;
  source_refresh_results: {
    ingresos: {
      status: string;
      business_date: string;
      rows_inserted: number;
    };
  };
  mart_refresh_result: {
    status: string;
    track_date: string;
    generation_mode: string;
    rows_inserted: number;
  };
}

export interface TrackAgregadorasIntegrationResponse {
  status: string;
  result: TrackAgregadorasIntegrationResult | null;
  message?: string;
  detail?: string;
}

export interface TrackRegionalRankingItem {
  region_key: string;
  region_label: string;
  ranking_position: number;
  total_regions: number;
  ingreso_real_total_mtd: string;
  meta_faycgo_mes: string;
  clientes_nuevos_real_mtd: number;
  total_branches: number;
  cumplimiento_ingreso_pct: string | null;
}

export interface TrackRegionalBranchDetailItem {
  sucursal_id: number | null;
  sucursal_canon: string;
  sucursal_name: string;
  orden_apertura: number | null;
  ingreso_real_total_mtd: string;
  meta_faycgo_mes: string;
  clientes_nuevos_real_mtd: number;
  cumplimiento_ingreso_pct: string | null;
}

export interface TrackRegionalDetailRankings {
  income_compliance_position: number | null;
  income_position: number | null;
  new_clients_position: number | null;
  total_regions: number;
}

export interface TrackRegionalDetailSummary {
  region_key: string;
  region_label: string;
  ingreso_real_total_mtd: string;
  meta_faycgo_mes: string;
  clientes_nuevos_real_mtd: number;
  total_branches: number;
  total_regions: number;
  cumplimiento_ingreso_pct: string | null;
}

export interface TrackRegionalDetailRegion {
  region_key: string;
  region_label: string;
  summary: TrackRegionalDetailSummary;
  rankings: TrackRegionalDetailRankings;
  branches: TrackRegionalBranchDetailItem[];
}

export interface TrackRegionalBusinessRule {
  key: string;
  label: string;
  description: string;
}

export interface TrackRegionalDetailResponse {
  track_date: string;
  generation_mode: TrackGenerationMode;
  rankings: {
    income_compliance: TrackRegionalRankingItem[];
    income: TrackRegionalRankingItem[];
    new_clients: TrackRegionalRankingItem[];
  };
  regions: TrackRegionalDetailRegion[];
  business_rules: TrackRegionalBusinessRule[];
}

export interface TrackRegionalOperationalResolvedVersion {
  id: number;
  version_type: string;
  status: string;
}

export interface TrackRegionalOperationalProjectionBase {
  status: 'available' | 'insufficient_history';
  method?: string;
  projected_close: string | null;

  window_calendar_days?: number;
  valid_daily_deltas?: number;
  recent_daily_average?: string | null;
  remaining_days?: number;
  projected_points?: TrackBranchOperationalProjectedPoint[];

  benchmark?: string | null;
  total_branches?: number;
  available_branches?: number;
  unavailable_branches_count?: number;
}

export interface TrackRegionalOperationalTargetProjection
  extends TrackRegionalOperationalProjectionBase {
  projected_gap_units?: string | null;
  projected_compliance_pct?: string | null;
}

export interface TrackRegionalOperationalLimitProjection
  extends TrackRegionalOperationalProjectionBase {
  projected_excess_units?: string | null;
  projected_remaining_margin?: string | null;
  projected_limit_usage_pct?: string | null;
}

export interface TrackRegionalOperationalPaceMetric {
  metric_key: 'clientes_nuevos' | 'reactivaciones';
  actual_mtd: string | null;
  monthly_target: string | null;
  actual_progress_pct: string | null;
  expected_progress_pct: string;
  expected_mtd: string | null;
  gap_units: string | null;
  gap_pct_points: string | null;
  remaining_to_target: string | null;
  projection?: TrackRegionalOperationalTargetProjection;
  status: string;
}

export interface TrackRegionalOperationalLimitMetric {
  metric_key: 'bajas';
  actual_mtd: string | null;
  monthly_limit: string | null;
  limit_usage_pct: string | null;
  remaining_margin: string | null;
  projection?: TrackRegionalOperationalLimitProjection;
  status: string;
}

export interface TrackRegionalOperationalIncomeProjection {
  status: 'available' | 'insufficient_history';
  method?: string;
  projected_close: string | null;
  benchmark?: string | null;
  projected_compliance_pct?: string | null;
  historical_progress_pct_at_cutoff?: string | null;
  historical_months?: number;
  confidence?: string;
  quality_issue?: {
    code?: string;
    message?: string;
    reasons?: string[];
  } | null;
}

export interface TrackRegionalOperationalTargetMetric {
  metric_key: 'domiciliados' | 'ingreso' | 'tienda';
  actual_mtd: string | null;
  monthly_target: string | null;
  compliance_pct: string | null;
  remaining_to_target: string | null;
  status: string;
  projection?:
    | TrackRegionalOperationalTargetProjection
    | TrackRegionalOperationalIncomeProjection;
}

export interface TrackRegionalOperationalUsersMetric {
  metric_key: 'usuarios';
  current_users: string | null;
  projected_close_users: string | null;
  users_gap: string | null;
  status: string;
}

export interface TrackRegionalOperationalMetrics {
  clientes_nuevos: TrackRegionalOperationalPaceMetric;
  reactivaciones: TrackRegionalOperationalPaceMetric;
  bajas: TrackRegionalOperationalLimitMetric;
  domiciliados: TrackRegionalOperationalTargetMetric;
  ingreso: TrackRegionalOperationalTargetMetric;
  tienda: TrackRegionalOperationalTargetMetric;
  usuarios: TrackRegionalOperationalUsersMetric;
}

export interface TrackRegionalOperationalBranch {
  sucursal_id: number | null;
  sucursal_canon: string;
  sucursal_name: string;
  orden_apertura: number | null;
  metrics: TrackRegionalOperationalMetrics;
}

export interface TrackRegionalOperationalRegion {
  region_key: string;
  region_label: string;
  summary: {
    total_branches: number;
    metrics: TrackRegionalOperationalMetrics;
  };
  branches: TrackRegionalOperationalBranch[];
}

export interface TrackRegionalOperationalPriorityItem {
  region_key: string;
  region_label: string;
  sucursal_canon: string;
  sucursal_name: string;
  metric_key: 'clientes_nuevos' | 'reactivaciones' | 'bajas' | 'domiciliados';
  actual_mtd: string;
  monthly_target?: string;
  monthly_limit?: string;
  actual_progress_pct?: string;
  expected_progress_pct?: string;
  expected_mtd?: string;
  gap_units?: string;
  gap_pct_points?: string;
  limit_usage_pct?: string;
  excess_units?: string;
  status: string;
}

export interface TrackRegionalOperationalPriorityGroup {
  metric_key: 'clientes_nuevos' | 'reactivaciones' | 'bajas' | 'domiciliados';
  metric_label: string;
  items: TrackRegionalOperationalPriorityItem[];
}

export interface TrackRegionalOperationalAccess {
  scope: 'global' | 'manager';
  is_global: boolean;
}

export interface TrackRegionalOperationalScopeSummary {
  scope: 'global' | 'manager';
  total_branches: number;
  metrics: TrackRegionalOperationalMetrics;
}

export interface TrackRegionalOperationalResponse {
  track_date: string;
  generation_mode: TrackGenerationMode;
  resolved_version: TrackRegionalOperationalResolvedVersion | null;

  access: TrackRegionalOperationalAccess;
  scope_summary: TrackRegionalOperationalScopeSummary | null;
  regions: TrackRegionalOperationalRegion[];
  priorities: TrackRegionalOperationalPriorityGroup[];
  business_rules: TrackRegionalBusinessRule[];
}

export type TrackBranchOperationalTrend =
  | 'IMPROVING'
  | 'DETERIORATING'
  | 'STABLE'
  | 'INSUFFICIENT_DATA';

export type TrackBranchOperationalDirection =
  | 'IMPROVING'
  | 'WORSENING'
  | 'STABLE'
  | 'NOT_APPLICABLE'
  | 'INSUFFICIENT_DATA';

export interface TrackBranchOperationalIdentity {
  sucursal_canon: string;
  sucursal_label: string;
  region_key: string | null;
  region_label: string | null;
}

export interface TrackBranchOperationalCutoff {
  track_date: string;
  target_month: string;
  generation_mode: TrackGenerationMode;
  track_daily_version_id: number | null;
  version_type: string | null;
  days_in_month: number;
  day_of_month: number;
  resolved_by: string;
  fallback_used: boolean | null;
}

export interface TrackBranchOperationalTrendFields {
  trend?: TrackBranchOperationalTrend;
  trend_net_change_pp?: string | null;
  trend_start_date?: string | null;
}

export interface TrackBranchOperationalProjectedPoint {
  track_date: string;
  projected_mtd: string;
}

export interface TrackBranchOperationalExpectedMonthlyCurvePoint {
  track_date: string;
  expected_mtd: string;
}


export interface TrackBranchOperationalProjectionBase {
  status: 'available' | 'insufficient_history';
  method: 'recent_valid_daily_average_7_calendar_days';
  window_calendar_days: number;
  valid_daily_deltas: number;
  recent_daily_average: string | null;
  remaining_days: number;
  projected_close: string | null;
  projected_points: TrackBranchOperationalProjectedPoint[];
}

export interface TrackBranchOperationalTargetProjection
  extends TrackBranchOperationalProjectionBase {
  projected_gap_units?: string | null;
  projected_compliance_pct?: string | null;
}

export interface TrackBranchOperationalLimitProjection
  extends TrackBranchOperationalProjectionBase {
  projected_excess_units?: string | null;
  projected_remaining_margin?: string | null;
  projected_limit_usage_pct?: string | null;
}

export interface TrackBranchOperationalActiveMembersProjectionComponent {
  actual_mtd: string | null;
  projected_close: string | null;
  remaining_projected: string | null;
}

export interface TrackBranchOperationalActiveMembersProjection {
  status: 'available' | 'insufficient_data';
  method: 'remaining_operational_component_projections';
  remaining_days: number;
  projected_close: string | null;
  projected_points: TrackBranchOperationalProjectedPoint[];
  components: Record<
    'clientes_nuevos' | 'reactivaciones' | 'bajas',
    TrackBranchOperationalActiveMembersProjectionComponent
  >;
  missing_components: string[];
}

export interface TrackBranchOperationalPaceMetric
  extends TrackBranchOperationalTrendFields {
  metric_key: 'clientes_nuevos' | 'reactivaciones' | 'domiciliados';
  actual_mtd: string | null;
  monthly_target: string | null;
  actual_progress_pct: string | null;
  expected_progress_pct: string;
  expected_mtd: string | null;
  gap_units: string | null;
  gap_pct_points: string | null;
  remaining_to_target: string | null;
  pace_pct: string | null;
  daily_delta: string | null;
  projection?: TrackBranchOperationalTargetProjection;
  status: string;
}

export interface TrackBranchOperationalLimitMetric
  extends TrackBranchOperationalTrendFields {
  metric_key: 'bajas';
  actual_mtd: string | null;
  monthly_limit: string | null;
  limit_usage_pct: string | null;
  remaining_margin: string | null;
  remaining_before_limit: string | null;
  excess_units: string | null;
  daily_delta: string | null;
  projection?: TrackBranchOperationalLimitProjection;
  status: string;
}

export interface TrackBranchOperationalIncomeProjection {
  status: 'available' | 'insufficient_history';
  method?: string;
  projected_close: string | null;
  historical_progress_pct_at_cutoff?: string | null;
  historical_months?: number;
  confidence?: string;
  quality_issue?: {
    code?: string;
    message?: string;
    reasons?: string[];
  } | null;
}

export interface TrackBranchOperationalTargetMetric {
  metric_key: 'ingreso' | 'tienda';
  actual_mtd: string | null;
  monthly_target: string | null;
  compliance_pct: string | null;
  remaining_to_target: string | null;
  daily_delta: string | null;
  status: string;
  base_mtd?: string | null;
  agregadoras_mtd?: string | null;
  projection?: TrackBranchOperationalIncomeProjection;
}

export interface TrackBranchOperationalUsersMetric {
  metric_key: 'usuarios';
  start_month: string | null;
  actual: string | null;
  change_from_start: string | null;
  projected_month_close: string | null;
  compliance_pct: string | null;
  occupancy_actual: string | null;
  occupancy_month_target: string | null;
  daily_delta: string | null;
  status: string;
}

export interface TrackBranchOperationalActiveMembersMetric {
  metric_key: 'socios_activos';
  start_month: string | null;
  actual_mtd: string | null;
  change_from_start: string | null;
  daily_delta: string | null;
  projection?: TrackBranchOperationalActiveMembersProjection;
  status: string;
}

export interface TrackBranchOperationalMetrics {
  clientes_nuevos: TrackBranchOperationalPaceMetric;
  reactivaciones: TrackBranchOperationalPaceMetric;
  bajas: TrackBranchOperationalLimitMetric;
  domiciliados: TrackBranchOperationalPaceMetric;
  ingreso: TrackBranchOperationalTargetMetric;
  usuarios: TrackBranchOperationalUsersMetric;
  socios_activos: TrackBranchOperationalActiveMembersMetric;
  tienda: TrackBranchOperationalTargetMetric;
}

export interface TrackBranchOperationalHistoryPoint {
  track_date: string;
  track_daily_version_id: number;
  previous_track_date: string | null;
  days_since_previous: number | null;
  is_consecutive_previous_date: boolean;
  metrics: TrackBranchOperationalMetrics;
}

export type TrackBranchOperationalChartComparisonPeriodKey =
  | 'current_month'
  | 'previous_month'
  | 'previous_year_same_month';

export type TrackBranchOperationalChartComparisonMetricKey =
  | 'clientes_nuevos'
  | 'reactivaciones'
  | 'domiciliados'
  | 'bajas'
  | 'socios_activos';

export interface TrackBranchOperationalChartComparisonPeriod {
  period_key: TrackBranchOperationalChartComparisonPeriodKey;
  target_month: string;
  date_from: string;
  date_to: string;
  days_in_month: number;
  comparison_day: number;
  comparison_date: string;
  is_closed: boolean;
  history_rows: number;
  expected_calendar_days: number;
  missing_dates: string[];
  has_gaps: boolean;
}

export interface TrackBranchOperationalChartComparisonPoint {
  track_date: string;
  day_of_month: number;
  track_daily_version_id: number;
  actual_mtd: string | null;
}

export interface TrackBranchOperationalChartComparisonSeries {
  period_key: TrackBranchOperationalChartComparisonPeriodKey;
  points: TrackBranchOperationalChartComparisonPoint[];
  same_day_point: TrackBranchOperationalChartComparisonPoint | null;
}

export interface TrackBranchOperationalChartComparisonMetric {
  metric_key: TrackBranchOperationalChartComparisonMetricKey;
  periods: Record<
    TrackBranchOperationalChartComparisonPeriodKey,
    TrackBranchOperationalChartComparisonSeries
  >;
}

export interface TrackBranchOperationalChartComparisons {
  periods: Record<
    TrackBranchOperationalChartComparisonPeriodKey,
    TrackBranchOperationalChartComparisonPeriod
  >;
  metrics: Record<
    TrackBranchOperationalChartComparisonMetricKey,
    TrackBranchOperationalChartComparisonMetric
  >;
}

export interface TrackBranchOperationalMetricChange {
  actual_delta: string | null;
  comparison_field: string | null;
  comparison_previous: string | null;
  comparison_current: string | null;
  comparison_delta_pp: string | null;
  direction: TrackBranchOperationalDirection;
}

export interface TrackBranchOperationalChangeVsPrevious {
  previous_track_date: string | null;
  days_since_previous: number | null;
  is_consecutive_previous_date: boolean;
  metrics: Partial<Record<keyof TrackBranchOperationalMetrics, TrackBranchOperationalMetricChange>>;
}

export type TrackBranchOperationalSummaryMetricKey =
  | 'clientes_nuevos'
  | 'reactivaciones'
  | 'domiciliados'
  | 'bajas'
  | 'ingreso';

export interface TrackBranchOperationalSummary {
  metric_key: TrackBranchOperationalSummaryMetricKey;
  severity: 'info' | 'success' | 'warning' | 'critical';
  title: string;

  actual_mtd: string | null;
  today_delta: string | null;

  pace_pct?: string | null;
  limit_usage_pct?: string | null;

  recent_daily_average?: string | null;
  required_daily_average?: string | null;
  remaining_days?: number;

  projected_close: string | null;
  benchmark: string | null;

  projected_gap_units?: string | null;
  projected_compliance_pct?: string | null;

  projected_excess_units?: string | null;
  projected_remaining_margin?: string | null;
  projected_limit_usage_pct?: string | null;

  trend?: TrackBranchOperationalTrend | null;
  projection_method?: string | null;

  source_signal_keys: string[];
}

export interface TrackBranchOperationalSignal {
  signal_key: string;
  metric_key: keyof TrackBranchOperationalMetrics;
  severity: 'info' | 'success' | 'warning' | 'critical';
  title: string;
  summary: string;
  evidence: Record<string, unknown>;
  status: 'active';
}

export interface TrackBranchOperationalDiagnosis {
  overall_status:
    | 'healthy'
    | 'watch'
    | 'attention_required'
    | 'critical'
    | 'insufficient_data';
  severity: 'info' | 'success' | 'warning' | 'critical';
  headline: string;
  summary: string;
  primary_blocker: string | null;
  supporting_signals: string[];
}

export interface TrackBranchOperationalRecommendation {
  priority: number;
  metric_key: keyof TrackBranchOperationalMetrics;
  title: string;
  reason: string;
  actions: string[];
  evidence_keys: string[];
}

export interface TrackBranchOperationalQuality {
  history_rows: number;
  expected_calendar_days: number;
  missing_dates: string[];
  has_gaps: boolean;
  latest_version_available: boolean;
  projection_available: boolean;
  warnings: string[];
}

export interface TrackBranchOperationalBusinessRules {
  clientes_nuevos_pacing: 'weekday_curve';
  reactivaciones_pacing: 'weekday_curve';
  bajas_rule: 'monthly_limit_consumption';
  domiciliados_pacing: 'calendar_linear';
  domiciliados_formula: 'day_of_month / days_in_month';
  projection_method: 'existing_stable_historical_pace' | 'source_aligned_income';
  operational_projection_method: 'recent_valid_daily_average_7_calendar_days';
  operational_projection_window_calendar_days: number;
  operational_projection_min_valid_deltas: number;
  active_members_observed_source: 'usuarios_activos_actual';
  active_members_start_source: 'socios_activos_inicio_mes_not_propagated_to_track_daily_mart';
  active_members_projection_method: 'remaining_operational_component_projections';
  active_members_projection_formula: string;
  income_signal_basis: 'projected_close_vs_monthly_target_only';
  trend_window_valid_cuts: number;
  trend_dead_band_pp: string;
  pace_severely_below_pct: string;
  bajas_high_limit_usage_pct: string;
  bajas_near_limit_usage_pct: string;
  bajas_signal_precedence: string[];
  income_linear_pacing_used: false;
  recommendation_strategy: 'primary_blocker_plus_distinct_active_metrics';
  recommendation_max_items: number;
}

export interface TrackBranchOperationalDetailResponse {
  status: 'ok';
  identity: TrackBranchOperationalIdentity;
  cutoff: TrackBranchOperationalCutoff;
  current: {
    metrics: TrackBranchOperationalMetrics | null;
  };
  expected_monthly_curves: {
    clientes_nuevos: TrackBranchOperationalExpectedMonthlyCurvePoint[];
    reactivaciones: TrackBranchOperationalExpectedMonthlyCurvePoint[];
    domiciliados: TrackBranchOperationalExpectedMonthlyCurvePoint[];
  };
  history: TrackBranchOperationalHistoryPoint[];
  chart_comparisons: TrackBranchOperationalChartComparisons;
  change_vs_previous: TrackBranchOperationalChangeVsPrevious;
  signals: TrackBranchOperationalSignal[];
  operational_summaries: TrackBranchOperationalSummary[];
  diagnosis: TrackBranchOperationalDiagnosis;
  recommendations: TrackBranchOperationalRecommendation[];
  quality: TrackBranchOperationalQuality;
  business_rules: TrackBranchOperationalBusinessRules;
}

export interface TrackBranchForecastDetailResolvedVersion {
  id: number;
}

export interface TrackBranchForecastDetailMetadata {
  sucursal_canon: string;
  track_date: string;
  target_month: string;
  cutoff_day: number;
  generation_mode: TrackGenerationMode;
  resolved_version: TrackBranchForecastDetailResolvedVersion;
  history_window: TrackVentaTotalForecastHistoryWindow;
  comparison_years: number[];
}

export interface TrackBranchForecastDetailTotalProjectionBasis {
  metric_basis: 'total_mtd';
  includes_agregadoras: true;
  source: 'existing_stable_forecast' | 'source_aligned_income';
}

export interface TrackBranchForecastDetailSummary
  extends Omit<TrackVentaTotalForecastSummary, 'real_base_mtd'> {
  real_base_mtd: number | null;
  total_projection_basis: TrackBranchForecastDetailTotalProjectionBasis;
}

export interface TrackBranchForecastDetailForecastContext {
  forecast_cutoff: TrackVentaTotalForecastCutoff;
  same_day_history: TrackVentaTotalForecastSameDayHistory;
}

export interface TrackBranchForecastDetailCurrentPoint {
  day: number;
  date: string;
  version_id: number;
  version_type: string;
  selection_reason: string;
  base_mtd: number | null;
  agregadora_mtd: number | null;
  total_mtd: number | null;
  base_daily: number | null;
  agregadora_daily: number | null;
  total_daily: number | null;
  daily_value_status: TrackBranchCurrentDailyValueStatus;
  daily_value_method: 'calendar_day_mtd_delta';
}

export type TrackBranchCurrentDailyValueStatus =
  | 'available'
  | 'available_with_negative_adjustment'
  | 'missing_previous_calendar_day'
  | 'inconsistent_components'
  | 'missing_cumulative_value';

export interface TrackBranchForecastDetailCurrentTrackSeries {
  source_basis: 'track_daily_mart';
  points_count: number;
  expected_days_to_cutoff: number;
  selected_days: number[];
  missing_dates: string[];
  points: TrackBranchForecastDetailCurrentPoint[];
}

export interface TrackBranchForecastDetailHistoricalDailyPoint {
  day: number;
  date: string;
  daily_total: number;
  cumulative_total: number;
  has_positive_sale_row: boolean;
}

export type TrackBranchForecastDetailHistoricalYearStatus =
  | 'available'
  | 'no_canonical_snapshot'
  | 'no_branch_rows';

export interface TrackBranchForecastDetailHistoricalYearItem {
  year: number;
  business_month: string;
  status: TrackBranchForecastDetailHistoricalYearStatus;
  snapshot_id: number | null;
  snapshot_business_date: string | null;
  days_in_month: number;
  days_with_positive_sale_row: number;
  first_positive_sale_date: string | null;
  last_positive_sale_date: string | null;
  mtd_at_cutoff: number | null;
  full_month_total: number | null;
  points: TrackBranchForecastDetailHistoricalDailyPoint[];
}

export interface TrackBranchForecastDetailHistoricalYearsCollection {
  source_basis: 'venta_total_base';
  items: TrackBranchForecastDetailHistoricalYearItem[];
}

export interface TrackBranchForecastDetailHistoricalExpectedPoint {
  day: number;
  date: string;
  historical_progress_pct: number;
  expected_daily_total: number;
  expected_cumulative_total: number;
  sample_years: number[];
  samples_count: number;
}

export interface TrackBranchForecastDetailExcludedYear {
  year: number;
  reason: string;
}

export type TrackBranchCalendarAlignedStatus =
  | 'available'
  | 'available_with_fallback'
  | 'no_comparable_history'
  | 'missing_cutoff_progress'
  | 'non_positive_segment_weight'
  | 'missing_calendar_sample';

export type TrackBranchCalendarAlignmentKind =
  | 'exact_ordinal_match'
  | 'last_weekday_occurrence_fallback';

export interface TrackBranchCalendarAlignedHistoricalSample {
  year: number;
  source_date: string;
  source_day: number;
  source_weekday: string;
  source_weekday_ordinal: number;
  alignment_kind: TrackBranchCalendarAlignmentKind;
  source_daily_total: number;
  source_full_month_total: number;
  sample_daily_share: number;
}

export interface TrackBranchCalendarAlignedDailyPoint {
  day: number;
  date: string;
  weekday: string;
  weekday_index: number;
  weekday_ordinal: number;
  alignment_key: string;
  raw_daily_weight: number | null;
  normalized_daily_weight: number | null;
  cumulative_weight: number | null;
  samples_count: number;
  sample_years: number[];
  used_fallback: boolean;
  historical_samples: TrackBranchCalendarAlignedHistoricalSample[];
}

export interface TrackBranchCalendarAlignedDistribution {
  status: TrackBranchCalendarAlignedStatus;
  method: 'weekday_ordinal_aligned_historical_weights';
  target_month: string;
  cutoff_day: number;
  historical_progress_pct_at_cutoff: number | null;
  comparison_years_requested: number[];
  comparison_years_used: number[];
  comparison_years_excluded: TrackBranchForecastDetailExcludedYear[];
  exact_matches_count: number;
  fallback_matches_count: number;
  points: TrackBranchCalendarAlignedDailyPoint[];
}

export type TrackBranchForecastDetailHistoricalExpectedStatus =
  | 'available'
  | 'no_comparable_history'
  | 'missing_expected_month_total';

export interface TrackBranchForecastDetailHistoricalExpectedCurve {
  source_basis: 'venta_total_base';
  status: TrackBranchForecastDetailHistoricalExpectedStatus;
  method: string;
  target_month: string;
  cutoff_day: number;
  comparison_years_requested: number[];
  comparison_years_used: number[];
  comparison_years_excluded: TrackBranchForecastDetailExcludedYear[];
  samples_count: number;
  historical_expected_month_total: number | null;
  historical_progress_pct_at_cutoff: number | null;
  historical_expected_mtd_at_cutoff: number | null;
  distribution_status: TrackBranchCalendarAlignedStatus | null;
  calendar_alignment_applied: boolean;
  points: TrackBranchForecastDetailHistoricalExpectedPoint[];
}

export type TrackBranchForecastDetailProjectedPointKind =
  | 'cutoff_anchor'
  | 'projected_future';

export interface TrackBranchForecastDetailProjectedPathPoint {
  day: number;
  date: string;
  point_kind: TrackBranchForecastDetailProjectedPointKind;
  historical_progress_pct: number;
  remaining_progress_share: number;
  projected_daily_increment: number;
  projected_cumulative_total: number;
}

export type TrackBranchForecastDetailProjectedPathStatus =
  | 'available'
  | 'expected_curve_unavailable'
  | 'missing_current_mtd'
  | 'missing_projected_close'
  | 'projection_below_current_mtd'
  | 'no_remaining_historical_progress'
  | 'inconsistent_month_end_projection';

export interface TrackBranchForecastDetailProjectedPath {
  status: TrackBranchForecastDetailProjectedPathStatus;
  method: 'historical_remaining_daily_weights';
  metric_basis: 'base_mtd';
  target_month: string;
  cutoff_day: number;
  current_mtd_at_cutoff: number | null;
  projected_close: number | null;
  projected_remaining: number | null;
  historical_progress_pct_at_cutoff: number | null;
  remaining_historical_progress: number | null;
  comparison_years_used: number[];
  samples_count: number;
  points: TrackBranchForecastDetailProjectedPathPoint[];
}

export type TrackBranchForecastDetailComparableProjectionStatus =
  | 'available'
  | 'blocked_by_forecast_quality'
  | 'missing_base_mtd'
  | 'invalid_historical_progress'
  | 'projected_path_unavailable';

export interface TrackBranchForecastDetailComparableBaseProjection {
  status: TrackBranchForecastDetailComparableProjectionStatus;
  method: 'stable_historical_pace_base' | 'source_aligned_base';
  formula: 'base_projected_close = real_base_mtd / historical_progress_pct' | 'base_projected_close = shared_ultra_forecast';
  metric_basis: 'base_mtd';
  projected_close: number | null;
  confidence: string;
  quality_issue: TrackVentaTotalForecastBranchHistoryWarning | null;
  path: TrackBranchForecastDetailProjectedPath | null;
}

export type TrackBranchGoalPaceStatus =
  | 'available'
  | 'no_goal'
  | 'partial_goal'
  | 'invalid_goal'
  | 'historical_curve_unavailable'
  | 'projection_unavailable';

export interface TrackBranchGoalPacePoint {
  day: number;
  date: string;
  historical_progress_pct: number;
  goal_expected_daily: number;
  goal_expected_cumulative: number;
}

export type TrackBranchGoalPaceProjectedPathPoint =
  TrackBranchForecastDetailProjectedPathPoint;

export type TrackBranchGoalPaceProjectedPath = Omit<
  TrackBranchForecastDetailProjectedPath,
  'metric_basis'
> & {
  metric_basis: 'total_mtd';
  points: TrackBranchGoalPaceProjectedPathPoint[];
};

export interface TrackBranchGoalPace {
  status: TrackBranchGoalPaceStatus;
  metric_basis: 'total_mtd';
  goal_metric_basis: 'total_mtd';
  distribution_basis: 'venta_total_base';
  method: 'goal_month_by_weekday_ordinal_aligned_historical_weights';
  includes_agregadoras: true;
  aggregadoras_assumed_same_daily_shape: true;
  comparability_note: string;
  goal_month: number | null;
  goal_expected_mtd_at_cutoff: number | null;
  real_mtd_at_cutoff: number | null;
  gap_vs_goal_pace: number | null;
  gap_vs_goal_pace_pct: number | null;
  remaining_to_goal: number | null;
  remaining_days: number;
  required_daily_average: number | null;
  projected_close: number | null;
  projected_gap_to_goal: number | null;
  projected_goal_attainment_pct: number | null;
  points: TrackBranchGoalPacePoint[];
  projected_path: TrackBranchGoalPaceProjectedPath | null;
}

export interface TrackBranchForecastDetailSeries {
  current_track: TrackBranchForecastDetailCurrentTrackSeries;
  historical_years: TrackBranchForecastDetailHistoricalYearsCollection;
  historical_expected: TrackBranchForecastDetailHistoricalExpectedCurve;
  comparable_base_projection: TrackBranchForecastDetailComparableBaseProjection;
}

export interface TrackBranchForecastDetailCurrentSeriesQuality {
  points_count: number;
  expected_days_to_cutoff: number;
  missing_dates: string[];
}

export interface TrackBranchForecastDetailSourceComparability {
  historical_basis: 'venta_total_base';
  current_comparable_basis: 'base_mtd';
  executive_total_basis: 'total_mtd';
  agregadoras_not_present_in_historical_series: true;
}

export interface TrackBranchForecastDetailDataQuality {
  forecast: TrackVentaTotalForecastDataQuality;
  current_series: TrackBranchForecastDetailCurrentSeriesQuality;
  source_comparability: TrackBranchForecastDetailSourceComparability;
  warnings: TrackVentaTotalForecastWarning[];
}

export interface TrackBranchForecastDetailResponse {
  status: 'ok';
  metadata: TrackBranchForecastDetailMetadata;
  summary: TrackBranchForecastDetailSummary;
  calendar_aligned_distribution: TrackBranchCalendarAlignedDistribution;
  goal_pace: TrackBranchGoalPace;
  forecast_context: TrackBranchForecastDetailForecastContext;
  series: TrackBranchForecastDetailSeries;
  data_quality: TrackBranchForecastDetailDataQuality;
}

export type TrackForecastCenterStatus = 'available' | 'partial' | 'unavailable';
export type TrackForecastCenterScope = 'national' | 'region' | 'authorized_pool' | 'branch';
export type TrackForecastCenterCohort = 'all' | 'total_ultra' | 'legacy_21' | 'new_gyms';
export type TrackForecastCenterBreakdownDimension = 'cohort' | 'region' | 'branch' | 'none';
export type TrackForecastCenterProjectionMethod =
  | 'branch_historical_calendar_weights'
  | 'linear_mtd_pace'
  | 'legacy_21_calendar_weights'
  | 'unavailable';
export type TrackForecastCenterProjectionMethodStatus = 'available' | 'unavailable';
export type TrackForecastCenterProjectionMethodReason =
  | 'source_aligned_linear'
  | 'unverified_income_components'
  | 'incomplete_income_sources'
  | 'sufficient_branch_history'
  | 'under_twelve_operating_months'
  | 'insufficient_comparable_branch_history'
  | 'projection_unavailable'
  | 'missing_dates'
  | 'inconsistent_current_real'
  | 'available_with_negative_adjustment'
  | 'missing_previous_calendar_day'
  | 'inconsistent_components'
  | 'missing_cumulative_value'
  | 'extreme_trend_factor'
  | 'historical_projection_unavailable'
  | 'legacy_fallback_not_allowed_for_cohort'
  | 'minimum_cutoff_day_not_reached'
  | 'invalid_real_mtd'
  | 'invalid_goal'
  | 'legacy_21_curve_unavailable'
  | 'non_positive_expected_share_at_cutoff'
  | 'insufficient_future_calendar_share'
  | 'projected_path_unavailable'
  | 'projected_path_expected_curve_unavailable'
  | 'projected_path_missing_current_mtd'
  | 'projected_path_missing_projected_close'
  | 'projected_path_projection_below_current_mtd'
  | 'projected_path_no_remaining_historical_progress'
  | 'projected_path_inconsistent_month_end_projection';
export type TrackForecastCenterCalendarMethod =
  'weekday_ordinal_aligned_historical_weights';

export interface TrackForecastCenterProjectionMethodCoverage {
  branch_count: number;
}

export type TrackForecastCenterProjectionMethods = Record<
  TrackForecastCenterProjectionMethod,
  TrackForecastCenterProjectionMethodCoverage
>;

export interface TrackForecastCenterBreakdownProjectionMethodCoverage
  extends TrackForecastCenterProjectionMethodCoverage {
  projected_branch_count: number;
}

export type TrackForecastCenterBreakdownProjectionMethods = Record<
  TrackForecastCenterProjectionMethod,
  TrackForecastCenterBreakdownProjectionMethodCoverage
>;

export interface TrackForecastCenterBranchProjection {
  projection_method: TrackForecastCenterProjectionMethod;
  projection_method_status: TrackForecastCenterProjectionMethodStatus;
  projection_is_provisional: boolean;
  projection_method_reason: TrackForecastCenterProjectionMethodReason;
  reference_branch_count: number | null;
  reference_sample_count: number | null;
  minimum_cutoff_day: number | null;
}

export interface TrackForecastCenterAccess {
  type: 'global' | 'primary_branch' | 'assigned_branches';
  is_global: boolean;
  authorized_branch_ids: number[];
  authorized_branch_count: number;
  fallback_used: boolean;
  fallback_reason: string | null;
}

export interface TrackForecastCenterCatalogContext {
  user_access_scope: TrackForecastCenterAccess;
  default_scope: TrackForecastCenterScope;
  default_scope_id: string | null;
  default_cohort: TrackForecastCenterCohort;
  default_generation_mode: TrackGenerationMode;
}

export interface TrackForecastCenterCapabilities {
  can_view_national: boolean;
  can_view_regions: boolean;
  can_view_authorized_pool: boolean;
  can_view_branches: boolean;
  can_drilldown: boolean;
  can_view_methodology: boolean;
}

export interface TrackForecastCenterCatalogScope {
  key: TrackForecastCenterScope;
  label: string;
}

export interface TrackForecastCenterCatalogCohort {
  key: TrackForecastCenterCohort;
  label: string;
}

export interface TrackForecastCenterCatalogRegion {
  region_key: string;
  label: string;
  authorized_branch_count: number;
  total_region_branch_count: number;
  is_partial_access: boolean;
}

export interface TrackForecastCenterCatalogBranch {
  sucursal_canon: string;
  sucursal_id: number;
  label: string;
  cohort: TrackForecastCenterCohort;
  region_key: string | null;
  operational_status: string;
}

export interface TrackForecastCenterCatalogsResponse {
  status: 'ok';
  context: TrackForecastCenterCatalogContext;
  capabilities: TrackForecastCenterCapabilities;
  scopes: TrackForecastCenterCatalogScope[];
  cohorts: TrackForecastCenterCatalogCohort[];
  regions: TrackForecastCenterCatalogRegion[];
  branches: TrackForecastCenterCatalogBranch[];
  generation_modes: TrackGenerationMode[];
}

export interface TrackForecastCenterMetricCoverage {
  status: TrackForecastCenterStatus;
  eligible_branch_count: number;
  included_branch_count: number;
  excluded_branch_count: number;
}

export interface TrackForecastCenterSummaryValues {
  goal_month: number | null;
  real_mtd: number | null;
  real_mtd_comparable_to_goal: number | null;
  real_mtd_comparable_to_pace: number | null;
  goal_expected_mtd_at_cutoff: number | null;
  gap_vs_goal_pace: number | null;
  gap_vs_goal_pace_pct: number | null;
  projected_close: number | null;
  projected_close_covered_subtotal?: number | null;
  projected_close_comparable_to_goal: number | null;
  goal_month_comparable_to_projection: number | null;
  real_mtd_comparable_to_projection: number | null;
  projected_gap_to_goal: number | null;
  projected_goal_attainment_pct: number | null;
  remaining_to_goal: number | null;
  remaining_days: number;
  required_daily_average: number | null;
}

export type TrackForecastCenterMetricKey = keyof TrackForecastCenterSummaryValues;
export type TrackForecastCenterMetricCoverageMap = Record<
  Exclude<TrackForecastCenterMetricKey, 'remaining_days' | 'projected_close_covered_subtotal'>,
  TrackForecastCenterMetricCoverage
>;

export interface TrackForecastCenterSummary extends TrackForecastCenterSummaryValues {
  branch_count: number;
  metric_coverage: TrackForecastCenterMetricCoverageMap;
}

export interface TrackForecastCenterSeriesPoint {
  date: string;
  day: number;
  daily: number | null;
  cumulative: number | null;
  status: TrackForecastCenterStatus;
  eligible_branch_count: number;
  included_branch_count: number;
  excluded_branch_count: number;
  expected_branches: number;
  included_branches: number;
  excluded_branches: number;
  exclusion_reasons: Record<string, number>;
  coverage: TrackForecastCenterMetricCoverage;
}

export interface TrackForecastCenterSeriesItem {
  status: TrackForecastCenterStatus;
  points: TrackForecastCenterSeriesPoint[];
}

export interface TrackForecastCenterSeries {
  actual: TrackForecastCenterSeriesItem;
  pace_actual: TrackForecastCenterSeriesItem;
  required: TrackForecastCenterSeriesItem;
  projection_actual: TrackForecastCenterSeriesItem;
  projection_required: TrackForecastCenterSeriesItem;
  projected: TrackForecastCenterSeriesItem;
}

export interface TrackForecastCenterContribution {
  real_mtd_share: number | null;
  projected_gap_share: number | null;
}

export interface TrackForecastCenterDrilldown {
  scope: TrackForecastCenterScope;
  scope_id?: string;
  cohort?: TrackForecastCenterCohort;
  analytic_route?: string;
}

export interface TrackForecastCenterBreakdownItem {
  key: string;
  label: string;
  dimension: Exclude<TrackForecastCenterBreakdownDimension, 'none'>;
  branch_count: number;
  summary: TrackForecastCenterSummaryValues;
  metric_coverage: TrackForecastCenterMetricCoverageMap;
  projection_methods: TrackForecastCenterBreakdownProjectionMethods;
  branch_projection: TrackForecastCenterBranchProjection | null;
  quality_status: TrackForecastCenterStatus;
  contribution: TrackForecastCenterContribution;
  drilldown: TrackForecastCenterDrilldown;
}

export interface TrackForecastCenterBreakdown {
  dimension: TrackForecastCenterBreakdownDimension;
  items: TrackForecastCenterBreakdownItem[];
}

export interface TrackForecastCenterQualityBranches {
  selected: number;
  included: number;
  with_track_row: number;
  with_goal: number;
  with_history: number;
  with_projection: number;
  with_calendar_fallback: number;
  with_daily_gaps: number;
  without_region: number;
  unauthorized_removed: number;
}

export interface TrackForecastCenterMonetaryCoverage {
  known_goal_amount: number | null;
  goal_amount_with_projection: number | null;
  projection_vs_known_goal_pct: number | null;
  real_amount_total: number | null;
  real_amount_comparable_to_goal: number | null;
  real_amount_with_projection: number | null;
  projection_real_coverage_pct: number | null;
}

export interface TrackForecastCenterExclusion {
  sucursal_canon: string | null;
  reasons: string[];
  stage: string;
  affects_metrics: string[];
}

export interface TrackForecastCenterGeneralFallback {
  type: 'authorization' | 'calendar';
  reason: string | null;
  branch_count?: number;
  branches?: string[];
}

export interface TrackForecastCenterLegacyProjectionFallback {
  type: 'legacy_21_calendar_projection_fallback';
  reason: 'insufficient_comparable_branch_history';
  branch_count: number;
  valid_branch_month_samples: number;
  contributing_branch_count: number;
  minimum_cutoff_day: number;
  calendar_method: TrackForecastCenterCalendarMethod;
}

export type TrackForecastCenterFallback =
  | TrackForecastCenterGeneralFallback
  | TrackForecastCenterLegacyProjectionFallback;

export interface TrackForecastCenterLegacyCurve {
  status: 'available' | 'unavailable';
  calendar_method: TrackForecastCenterCalendarMethod;
  valid_branch_month_samples: number;
  contributing_branch_count: number;
  weights_sum: number;
  excluded_sample_counts: Record<string, number>;
  target_month: string;
  cutoff_minimum_day: number;
}

export interface TrackForecastCenterCutoff {
  track_daily_version_id: number;
  version_type: string;
  status: string;
  canonical_snapshot_id: number | null;
  canonical_business_date: string | null;
}

export interface TrackForecastCenterMethodology {
  projection_formula: 'source_aligned_income' | 'method_dependent_by_operational_age';
  forecast_policy?: string | null;
  historical_projection_formula:
    'projected_close = ultra_mtd / historical_progress_pct + aggregators_linear' | 'projected_close = real_mtd / historical_progress_pct' | 'sum(source_actual + median(last_3_months_remaining))' | 'ultra_mtd / december_national_progress + providers_3m';
  linear_projection_formula:
    'projected_close = ultra_linear + aggregators_linear' | 'projected_close = real_mtd / cutoff_day * days_in_month';
  operational_age_threshold_months: 3 | 12;
  projection_method_resolution: {
    under_threshold: 'linear_mtd_pace';
    at_or_above_threshold: 'branch_historical_calendar_weights';
    without_operational_date: 'verified_history_or_linear' | 'legacy_rules';
  };
  calendar_method: TrackForecastCenterCalendarMethod;
  goal_basis: 'total_mtd';
  distribution_basis: 'venta_total_base';
  aggregadoras_assumed_same_daily_shape: boolean;
  aggregate_method: 'sum_branch_forecasts';
  projection_method_priority: TrackForecastCenterProjectionMethod[];
  fallback_is_linear: boolean;
}

export interface TrackForecastCenterLoaderInvocations {
  mart: number;
  targets: number;
  current_daily_versions: number;
  historical_snapshots_and_daily_totals: number;
  canonical_cutoff: number;
}

export interface TrackForecastCenterQuality {
  provider_max_lag_days?: number | null;
  status: TrackForecastCenterStatus;
  branches: TrackForecastCenterQualityBranches;
  monetary_coverage: TrackForecastCenterMonetaryCoverage;
  exclusions: TrackForecastCenterExclusion[];
  fallbacks: TrackForecastCenterFallback[];
  projection_methods: TrackForecastCenterProjectionMethods;
  selected_branch_projection: TrackForecastCenterBranchProjection | null;
  legacy_21_curve: TrackForecastCenterLegacyCurve;
  cutoff: TrackForecastCenterCutoff;
  loader_invocations: TrackForecastCenterLoaderInvocations;
  methodology: TrackForecastCenterMethodology;
}

export interface TrackForecastCenterContext {
  requested_track_date: string;
  resolved_track_date: string;
  target_month: string;
  generation_mode: TrackGenerationMode;
  scope: TrackForecastCenterScope;
  scope_id: string | null;
  cohort: TrackForecastCenterCohort;
  user_access_scope: TrackForecastCenterAccess;
  resolved_version: {
    id: number;
    version_type: string;
    status: string;
    generated_at_utc: string;
  };
}

export interface TrackForecastCenterResponse {
  status: 'ok';
  context: TrackForecastCenterContext;
  summary: TrackForecastCenterSummary;
  series: TrackForecastCenterSeries;
  breakdown: TrackForecastCenterBreakdown;
  quality: TrackForecastCenterQuality;
}

export interface TrackForecastCenterParams {
  track_date: string;
  generation_mode: TrackGenerationMode;
  scope: TrackForecastCenterScope;
  scope_id?: string | null;
  cohort: TrackForecastCenterCohort;
  breakdown: TrackForecastCenterBreakdownDimension;
}

@Injectable({
  providedIn: 'root',
})
export class TrackService {
  private readonly baseUrl = `${environment.apiUrl}/track`;
  private readonly trackAlertsBaseUrl = `${environment.apiUrl}/track-alerts`;

  constructor(private readonly http: HttpClient) {}

  runDailyPipeline(
    trackDate: string,
    generationMode: TrackGenerationMode,
  ): Observable<TrackPipelineResponse> {
    const payload: TrackPipelineRequest = {
      track_date: trackDate,
      generation_mode: generationMode,
    };

    return this.http.post<TrackPipelineResponse>(
      `${this.baseUrl}/run-daily-pipeline`,
      payload,
    );
  }

  runAgregadorasIntegration(
    payload: TrackAgregadorasIntegrationRequest,
  ) {
    return this.http.post<TrackAgregadorasIntegrationResponse>(
      `${this.baseUrl}/run-agregadoras-integration`,
      payload,
    );
  }

  requestCanonicalClose(
    trackDate: string,
  ): Observable<TrackCanonicalCloseRequestResponse> {
    return this.http.post<TrackCanonicalCloseRequestResponse>(
      `${this.baseUrl}/request-canonical-close`,
      {
        track_date: trackDate,
      },
    );
  }

  getCanonicalCloseStatus(
    trackDate: string,
  ): Observable<TrackCanonicalCloseStatusResponse> {
    const params = new HttpParams().set(
      'track_date',
      trackDate,
    );

    return this.http.get<TrackCanonicalCloseStatusResponse>(
      `${this.baseUrl}/canonical-close-status`,
      { params },
    );
  }

  getDailyMart(
    trackDate: string,
    generationMode: TrackGenerationMode,
  ): Observable<TrackDailyMartResponse> {
    const params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode);

    return this.http.get<TrackDailyMartResponse>(
      `${this.baseUrl}/daily-mart`,
      { params },
    );
  }

  downloadDailyMartExcel(
    trackDate: string,
    generationMode: TrackGenerationMode,
  ) {
    const params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode);

    return this.http.get(`${this.baseUrl}/daily-mart/export-xlsx`, {
      params,
      responseType: 'blob',
    });
  }

  getRegionalDetail(
    trackDate: string,
    generationMode: TrackGenerationMode = 'manual_preview',
  ): Observable<TrackRegionalDetailResponse> {
    const params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode);

    return this.http.get<TrackRegionalDetailResponse>(
      `${this.trackAlertsBaseUrl}/regional-detail`,
      { params },
    );
  }

  getRegionalOperationalDetail(
    trackDate: string,
    generationMode: TrackGenerationMode = 'manual_preview',
  ): Observable<TrackRegionalOperationalResponse> {
    const params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode)
      .set('view', 'operational');

    return this.http.get<TrackRegionalOperationalResponse>(
      `${this.trackAlertsBaseUrl}/regional-detail`,
      { params },
    );
  }

  getBranchOperationalDetail(
    sucursalCanon: string,
    trackDate: string,
    generationMode: TrackGenerationMode = 'manual_preview',
  ): Observable<TrackBranchOperationalDetailResponse> {
    const params = new HttpParams()
      .set('sucursal_canon', sucursalCanon)
      .set('track_date', trackDate)
      .set('generation_mode', generationMode);

    return this.http.get<TrackBranchOperationalDetailResponse>(
      `${this.trackAlertsBaseUrl}/branch-operational-detail`,
      { params },
    );
  }


  getForecastBranches(): Observable<TrackForecastBranchesResponse> {
    return this.http.get<TrackForecastBranchesResponse>(
      `${this.baseUrl}/forecast/branches`,
    );
  }

  getForecastCenterCatalogs(): Observable<TrackForecastCenterCatalogsResponse> {
    return this.http.get<TrackForecastCenterCatalogsResponse>(
      `${this.baseUrl}/forecast/center/catalogs`,
    );
  }

  getForecastCenter(
    request: TrackForecastCenterParams,
  ): Observable<TrackForecastCenterResponse> {
    let params = new HttpParams()
      .set('track_date', request.track_date)
      .set('generation_mode', request.generation_mode)
      .set('scope', request.scope)
      .set('cohort', request.cohort)
      .set('breakdown', request.breakdown);

    const scopeId = request.scope_id?.trim();
    if (scopeId) {
      params = params.set('scope_id', scopeId);
    }

    return this.http.get<TrackForecastCenterResponse>(
      `${this.baseUrl}/forecast/center`,
      { params },
    );
  }

  getBranchForecastDetail(
    sucursalCanon: string,
    trackDate: string,
    generationMode: TrackGenerationMode,
  ): Observable<TrackBranchForecastDetailResponse> {
    const params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode);
    const encodedBranch = encodeURIComponent(sucursalCanon.trim().toUpperCase());

    return this.http.get<TrackBranchForecastDetailResponse>(
      `${this.baseUrl}/forecast/branches/${encodedBranch}/detail`,
      { params },
    );
  }

  getVentaTotalForecast(
    trackDate: string,
    generationMode: TrackGenerationMode,
    scope: TrackVentaTotalForecastScope = 'national',
    branch?: string | null,
  ): Observable<TrackVentaTotalForecastResponse> {
    let params = new HttpParams()
      .set('track_date', trackDate)
      .set('generation_mode', generationMode)
      .set('scope', scope);

    const branchValue = (branch || '').trim();

    if (scope === 'branch' && branchValue) {
      params = params.set('branch', branchValue.toUpperCase());
    }

    return this.http.get<TrackVentaTotalForecastResponse>(
      `${this.baseUrl}/forecast/venta-total`,
      { params },
    );
  }

  getBranchHistory(
    sucursalCanon: string,
    targetMonth: string,
    generationMode: TrackGenerationMode,
  ): Observable<TrackBranchHistoryResponse> {
    const params = new HttpParams()
      .set('sucursal_canon', sucursalCanon)
      .set('target_month', targetMonth)
      .set('generation_mode', generationMode);

    return this.http.get<TrackBranchHistoryResponse>(
      `${this.baseUrl}/branch-history`,
      { params },
    );
  }
}




export interface TrackBranchHistoryResponse {
  status: 'ok' | 'error';
  sucursal_canon?: string;
  generation_mode?: TrackGenerationMode;
  days_requested?: number;
  total_rows?: number;
  rows?: TrackDailyMartRow[];
  message?: string;
  detail?: string;
}
