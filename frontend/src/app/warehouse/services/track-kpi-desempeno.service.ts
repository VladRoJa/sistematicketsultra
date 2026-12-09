import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from 'src/environments/environment'; 

export type KpiDesempenoSectionStatus = 'ok' | 'empty';

export type KpiDesempenoHistoryGranularity =
  | 'monthly'
  | 'bimonthly'
  | 'quarterly';

export type KpiDesempenoDisplayGranularity =
  | 'weekly'
  | KpiDesempenoHistoryGranularity;

export interface KpiDesempenoMonthlyReportParams {
  sociosMetric?: 'ultra' | 'agregadoras' | 'totales';
  preloadSocios?: boolean;
  targetMonth: string;
  startMonth?: string;
  historyGranularity?: KpiDesempenoDisplayGranularity;
  includeCurrentMonth?: boolean;
}

export interface KpiDesempenoMetadata {
  source: string;
  report_type_key: string;
  snapshot_kind: string;
  canonical_only: boolean;
  target_month: string;
  start_month: string;
  history_granularity: KpiDesempenoHistoryGranularity;
  timezone: string;
  permissions_mode: string;
}

export interface KpiDesempenoWarning {
  code: string;
  message: string;
  [key: string]: unknown;
}

export interface KpiDesempenoResolvedSnapshot {
  snapshot_id: number;
  business_date: string;
  captured_at?: string | null;
  row_count_valid?: number | null;
  row_count_rejected?: number | null;
}

export interface KpiDesempenoSource {
  snapshot_id: number;
  business_date: string;
  report_type_key: string;
  snapshot_kind: string;
  is_canonical: boolean;
  captured_at?: string | null;
}

export interface KpiDesempenoBranchCapacity {
  m2_sin_circulaciones: number;
  target_1_5: number;
  target_2_0: number;
  source?: {
    track_daily_mart_id?: number | null;
    track_date?: string | null;
    target_month?: string | null;
  } | null;
}

export interface KpiDesempenoBranch {
  sucursal_raw: string;
  sucursal_canon: string | null;
  track_label: string;
  display_order: number | null;
  is_track_active: boolean | null;
  capacity?: KpiDesempenoBranchCapacity | null;
}

export interface KpiDesempenoMonthlyMetrics {
  socios_activos_inicio_mes: number;
  socios_activos_cierre_mes: number;
  socios_activos_cierre_mes_anterior: number | null;
  crecimiento_inter_mensual: number | null;
  diferencia_bases: number | null;
  clientes_nuevos: number;
  reactivaciones: number;
  bajas: number;
  crecimiento_real: number;
  movimiento_reportado: number;
  ajuste_no_explicado: number;
}

export interface KpiDesempenoMonthlyRow {
  branch: KpiDesempenoBranch;
  metrics: KpiDesempenoMonthlyMetrics;
  source: KpiDesempenoSource;
}

export interface KpiDesempenoWeeklyPeriod {
  period_key: string;
  label: string;
  granularity?: KpiDesempenoHistoryGranularity;
  date_from: string;
  date_to: string;
  resolved_snapshot: KpiDesempenoResolvedSnapshot | null;
}

export interface KpiDesempenoWeeklyMetrics {
  socios_activos_inicio_mes: number;
  socios_activos_cierre_semana: number;
  socios_activos_cierre_periodo?: number;
  clientes_nuevos_mtd: number;
  reactivaciones_mtd: number;
  bajas_mtd: number;
  crecimiento_real_mtd: number;
  movimiento_reportado_mtd: number;
  ajuste_no_explicado_mtd: number;
}

export interface KpiDesempenoWeeklyRow {
  period: {
    period_key: string;
    label: string;
    granularity?: KpiDesempenoHistoryGranularity;
    date_from: string;
    date_to: string;
  };
  branch: KpiDesempenoBranch;
  metrics: KpiDesempenoWeeklyMetrics;
  source: KpiDesempenoSource;
}

export interface KpiDesempenoHistoricalMetrics {
  socios_activos_inicio_periodo: number;
  socios_activos_cierre_periodo: number;
  clientes_nuevos_mtd_snapshot: number;
  reactivaciones_mtd_snapshot: number;
  bajas_mtd_snapshot: number;
  crecimiento_real_snapshot: number;
  movimiento_reportado_snapshot: number;
  ajuste_no_explicado_snapshot: number;
}

export interface KpiDesempenoHistoricalRow {
  period_key: string;
  label: string;
  date_from: string;
  date_to: string;
  resolved_snapshot: KpiDesempenoResolvedSnapshot | null;
  metrics: KpiDesempenoHistoricalMetrics | null;
  source: KpiDesempenoSource | null;
}

export interface KpiDesempenoBaseSection {
  key: string;
  title: string;
  chart_type: string;
  status: KpiDesempenoSectionStatus;
  target_month?: string;
  warnings: KpiDesempenoWarning[];
}

export interface KpiDesempenoWeeklySection extends KpiDesempenoBaseSection {
  key: 'weekly_closing';
  periods: KpiDesempenoWeeklyPeriod[];
  totals_by_period: Record<string, KpiDesempenoWeeklyMetrics>;
  data: KpiDesempenoWeeklyRow[];
}

export interface KpiDesempenoWeeklyBranchSeriesSection extends KpiDesempenoBaseSection {
  key: 'weekly_branch_series';
  start_month: string;
  end_month: string;
  periods: KpiDesempenoWeeklyPeriod[];
  data: KpiDesempenoWeeklyRow[];
}
export interface KpiDesempenoHistoricalBranchSeriesSection extends KpiDesempenoBaseSection {
  key: 'historical_branch_series';
  start_month: string;
  end_month: string;
  granularity: KpiDesempenoHistoryGranularity;
  periods: KpiDesempenoWeeklyPeriod[];
  data: KpiDesempenoWeeklyRow[];
}
export interface KpiDesempenoYearOverlayMonth {
  estado?: string;
  missing_components?: Array<{ branch: string; components: string[] }>;
  estimado?: boolean;
  config_version?: number;
  metrics?: Record<string, number | null>;
  coverage?: { observed: number; expected: number; closed: boolean };
  month: number;
  label: string;
  socios_activos_cierre_mes: number | null;
  is_provisional?: boolean;
  source: KpiDesempenoSource | null;
}

export interface KpiDesempenoYearOverlaySeries {
  year: number;
  months: KpiDesempenoYearOverlayMonth[];
}

export interface KpiDesempenoYearOverlayCoverage {
  partial_snapshots_count?: number;
  legacy_ultra_only_count?: number;
  incomplete_closed_snapshots_count?: number;
  expected_snapshots_count: number;
  resolved_snapshots_count: number;
}

export interface KpiDesempenoMonthlyBranchYearOverlayRow {
  branch: KpiDesempenoBranch;
  series: KpiDesempenoYearOverlaySeries[];
}

export interface KpiDesempenoMonthlyBranchYearOverlaySection extends KpiDesempenoBaseSection {
  key: 'monthly_branch_year_overlay';
  start_year: number;
  end_year: number;
  end_month: string;
  current_month?: string | null;
  current_snapshot?: KpiDesempenoResolvedSnapshot | null;
  years: number[];
  months: Array<{
    month: number;
    label: string;
  }>;
  coverage: KpiDesempenoYearOverlayCoverage;
  data: KpiDesempenoMonthlyBranchYearOverlayRow[];
}

export interface KpiDesempenoMonthlySection extends KpiDesempenoBaseSection {
  key: 'monthly_closing';
  previous_month: string;
  previous_resolved_snapshot: KpiDesempenoResolvedSnapshot | null;
  resolved_snapshot: KpiDesempenoResolvedSnapshot | null;
  totals: KpiDesempenoMonthlyMetrics | Record<string, never>;
  data: KpiDesempenoMonthlyRow[];
}

export interface KpiDesempenoHistoricalSection extends KpiDesempenoBaseSection {
  key: 'historical_closing';
  start_month: string;
  end_month: string;
  granularity: KpiDesempenoHistoryGranularity;
  periods_count: number;
  resolved_periods_count: number;
  data: KpiDesempenoHistoricalRow[];
}

export type KpiDesempenoSection =
  | KpiDesempenoMonthlyBranchYearOverlaySection
  | KpiDesempenoHistoricalBranchSeriesSection
  | KpiDesempenoWeeklyBranchSeriesSection
  | KpiDesempenoWeeklySection
  | KpiDesempenoMonthlySection
  | KpiDesempenoHistoricalSection;

export interface KpiDesempenoMonthlyReportResponse {
  status: string;
  module: string;
  phase: string;
  metadata: KpiDesempenoMetadata;
  sections: KpiDesempenoSection[];
  monthly_branch_year_overlays?: Record<'ultra' | 'agregadoras' | 'totales', KpiDesempenoMonthlyBranchYearOverlaySection>;
}

@Injectable({
  providedIn: 'root',
})
export class TrackKpiDesempenoService {
  private readonly apiUrl = `${environment.apiUrl}/track/kpi-desempeno`;

  constructor(private readonly http: HttpClient) {}

  getEquivalentCapabilities(): Observable<{ enabled: boolean; can_configure: boolean }> {
    return this.http.get<{ enabled: boolean; can_configure: boolean }>(`${environment.apiUrl}/track/equivalent-factors/capabilities`);
  }

  getFactorConfiguration(): Observable<EquivalentConfiguration> {
    return this.http.get<EquivalentConfiguration>(`${environment.apiUrl}/track/equivalent-factors/config`);
  }

  getFactorAudit(before?: number): Observable<EquivalentAuditPage> {
    const params = before === undefined ? {} : { before: String(before) };
    return this.http.get<EquivalentAuditPage>(`${environment.apiUrl}/track/equivalent-factors/audit`, { params });
  }

  previewFactorChange(change: EquivalentChange): Observable<EquivalentPreview> {
    return this.http.post<EquivalentPreview>(`${environment.apiUrl}/track/equivalent-factors/preview`, change);
  }

  confirmFactorChange(token: string): Observable<{ version: number }> {
    return this.http.post<{ version: number }>(`${environment.apiUrl}/track/equivalent-factors/confirm`, { token, confirmed: true });
  }

  getMonthlyReport(
    params: KpiDesempenoMonthlyReportParams,
  ): Observable<KpiDesempenoMonthlyReportResponse> {
    let httpParams = new HttpParams().set('target_month', params.targetMonth);
    if (params.sociosMetric) {
      httpParams = httpParams.set('socios_metric', params.sociosMetric);
    }

    if (params.preloadSocios) {
      httpParams = httpParams.set('preload_socios', 'true');
    }
    if (params.includeCurrentMonth) {
      httpParams = httpParams.set('include_current_month', 'true');
    }

    if (params.startMonth) {
      httpParams = httpParams.set('start_month', params.startMonth);
    }

    if (params.historyGranularity && params.historyGranularity !== 'weekly') {
      httpParams = httpParams.set(
        'history_granularity',
        params.historyGranularity,
      );
    }

    return this.http.get<KpiDesempenoMonthlyReportResponse>(
      `${this.apiUrl}/monthly-report`,
      {
        params: httpParams,
      },
    );
  }
}

export interface EquivalentCategory { id: number; provider: string; key: string; name: string; active: boolean; estimated: boolean; }
export interface EquivalentFactor { category_id: number; effective_from: string; version: number; divisor: string; }
export interface EquivalentAssignment { branch: string; provider: string; category_id: number; effective_from: string; version: number; }
export interface EquivalentConfiguration {
  version: number;
  categories: EquivalentCategory[];
  factors: EquivalentFactor[];
  assignments: EquivalentAssignment[];
  branches: Array<{ canon: string; label: string }>;
}
export type EquivalentChange =
  | { operation: 'category_create'; provider: string; key: string; name: string; reason: string }
  | { operation: 'category_update'; category_id: number; name: string; active: boolean; reason: string }
  | { operation: 'factor'; category_id: number; divisor: string; effective_from: string; reason: string }
  | { operation: 'assignment'; category_id: number; branches: string[]; effective_from: string; reason: string };
export interface EquivalentImpactExample {
  branch: string; before: Record<string, number | null>; after: Record<string, number | null>;
  estado: string; estimado: boolean;
}
export interface EquivalentPreview {
  version: number; token: string; change: EquivalentChange;
  before: EquivalentConfiguration; after: EquivalentConfiguration;
  impact: { affected_branches: string[]; periods: Array<{ period: string; sources: { fecha_corte: string | null }; examples: EquivalentImpactExample[]; missing_branches: string[] }> };
}
export interface EquivalentAuditPage {
  items: Array<{ version: number; actor_id: number | null; created_at: string; operation: string; reason: string; before: unknown; after: unknown }>;
  next_before: number | null;
}



