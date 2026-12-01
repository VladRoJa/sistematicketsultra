import { CommonModule } from '@angular/common';
import { Component, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCardModule } from '@angular/material/card';
import {
  MatDialog,
  MatDialogModule,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatSelectModule } from '@angular/material/select';

import { DateRangeSelectorComponent } from '../../shared/date-range-selector/date-range-selector.component';

import {
  AttendanceAgeBucket,
  AttendanceBaseHealth,
  AttendanceBaseHealthMemberStatus,
  AttendanceBaseHealthOtherAccessTariff,
  AttendanceBranch,
  AttendanceBranchRanking,
  AttendanceCatalogs,
  AttendanceDashboard,
  AttendanceDashboardView,
  AttendanceHour,
  AttendanceDetailRequest,
  AttendanceInterval,
  AttendanceMonthlyVisitStatus,
  AttendanceRetentionStatus,
  AttendanceRetentionRisk,
  AttendanceBaseHealthRequest,
  AttendanceRetentionCohort,
  AttendanceRetentionCohortStatus,
  AttendanceTypeDistribution,
} from './attendance.models';
import { AttendanceBaseHealthDetailDialogComponent } from './attendance-base-health-detail-dialog.component';
import { AttendanceDetailDialogComponent } from './attendance-detail-dialog.component';
import { AttendanceService } from './attendance.service';

interface OccupancyChartPoint {
  x: number;
  y: number;
  value: number;
  minute: number;
  label: string;
}

interface OccupancyChartTick {
  x: number;
  label: string;
}

interface OccupancyChartYTick {
  y: number;
  label: string;
}

interface OccupancyChartModel {
  width: number;
  height: number;
  plotX: number;
  plotY: number;
  plotWidth: number;
  plotHeight: number;
  points: string;
  pointItems: OccupancyChartPoint[];
  xTicks: OccupancyChartTick[];
  yTicks: OccupancyChartYTick[];
}

interface HourBarModel {
  hour: number;
  label: string;
  entries: number;
  heightPercent: number;
}

interface AgeBarModel {
  label: string;
  value: number;
  widthPercent: number;
}

interface AttendanceTypeBarModel {
  attendanceType: string;
  label: string;
  value: number;
}

type DistributionMetric =
  | 'visits'
  | 'unique_members';

type RankingSortKey =
  | 'rank'
  | 'branch_name'
  | 'visits'
  | 'unique_members'
  | 'peak_occupancy';

type RankingSortDirection = 'asc' | 'desc';

@Component({
  selector: 'app-attendance-dashboard',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatButtonModule,
    MatCardModule,
    MatDialogModule,
    MatFormFieldModule,
    MatInputModule,
    MatProgressSpinnerModule,
    MatSelectModule,
    DateRangeSelectorComponent,
  ],
  templateUrl: './attendance-dashboard.component.html',
  styleUrls: ['./attendance-dashboard.component.css'],
})
export class AttendanceDashboardComponent implements OnInit {
  catalogs: AttendanceCatalogs | null = null;
  dashboard: AttendanceDashboard | null = null;
  baseHealth: AttendanceBaseHealth | null = null;
  activeView: AttendanceDashboardView = 'summary';

  dateFrom = '';
  dateTo = '';
  selectedRegionKey: string | null = null;
  selectedBranchId: number | null = null;
  selectedAttendanceType = 'SOCIO';
  private summaryAttendanceType = 'SOCIO';

  loading = false;
  errorMessage = '';
  showFullRanking = false;
  rankingSortKey: RankingSortKey = 'visits';
  rankingSortDirection: RankingSortDirection = 'desc';

  occupancyChart: OccupancyChartModel | null = null;
  hourBars: HourBarModel[] = [];
  ageBars: AgeBarModel[] = [];
  attendanceTypeBars: AttendanceTypeBarModel[] = [];
  distributionMetric: DistributionMetric = 'visits';
  showAllOtherActiveAccessTariffs = false;

  private readonly numberFormatter = new Intl.NumberFormat('es-MX');
  private activeViewRequestId = 0;
  private cohortRequestId = 0;
  private riskRequestId = 0;
  private cohortFilters: AttendanceBaseHealthRequest | null = null;
  private riskFilters: AttendanceBaseHealthRequest | null = null;
  riskDate = '';
  risk: AttendanceRetentionRisk | null = null;
  riskLoading = false;
  riskError = '';
  riskLoaded = false;
  cohortDate = '';
  cohortEndDate = '';
  cohort: AttendanceRetentionCohort | null = null;
  cohortLoading = false;
  cohortError = '';

  constructor(
    private readonly attendanceService: AttendanceService,
    private readonly dialog: MatDialog,
  ) {}

  ngOnInit(): void {
    this.loadCatalogs();
  }

  get loadingLabel(): string {
    return this.activeView === 'base-health'
      ? 'Consultando salud de la base...'
      : 'Consultando asistencia...';
  }

  get isSummaryView(): boolean {
    return this.activeView === 'summary';
  }

  get isBaseHealthView(): boolean {
    return this.activeView === 'base-health';
  }

  get isRetentionView(): boolean {
    return this.activeView === 'retention';
  }

  get monthlyVisitTotal(): number {
    return this.baseHealth?.monthly_visits?.distribution.reduce((total, bucket) => total + bucket.count, 0) ?? 0;
  }

  get hasBaseHealthSource(): boolean {
    return Boolean(
      this.baseHealth?.source.available,
    );
  }

  get otherActiveAccessItems(): AttendanceBaseHealthOtherAccessTariff[] {
    const distribution = (
      this.baseHealth?.other_active_accesses
        .tariff_distribution
      ?? []
    );

    return this.showAllOtherActiveAccessTariffs
      ? distribution
      : distribution.slice(0, 5);
  }

  get otherActiveAccessRemainingTariffs(): number {
    const total = (
      this.baseHealth?.other_active_accesses
        .tariff_distribution.length
      ?? 0
    );

    return Math.max(0, total - 5);
  }

  get availableBranches(): AttendanceBranch[] {
    const branches = this.catalogs?.branches ?? [];

    if (!this.selectedRegionKey) {
      return branches;
    }

    return branches.filter(
      (branch) =>
        branch.region_key === this.selectedRegionKey,
    );
  }

  get hasData(): boolean {
    return Boolean(
      this.dashboard
      && this.dashboard.summary.visits > 0,
    );
  }

  get periodLabel(): string {
    if (!this.dateFrom || !this.dateTo) {
      return 'Sin periodo';
    }
    if (this.dateFrom === this.dateTo) {
      return this.formatDate(this.dateFrom);
    }
    return `${this.formatDate(this.dateFrom)} – ${this.formatDate(this.dateTo)}`;
  }

  get visibleBranchRanking(): AttendanceBranchRanking[] {
    const ranking = this.sortedBranchRanking;
    return this.showFullRanking
      ? ranking
      : ranking.slice(0, 10);
  }

  get hasMoreRankingRows(): boolean {
    return (this.dashboard?.branch_ranking.length ?? 0) > 10;
  }

  get rankingSortSummary(): string {
    const labels: Record<RankingSortKey, string> = {
      rank: 'posición',
      branch_name: 'sucursal',
      visits: 'visitas',
      unique_members: 'únicos',
      peak_occupancy: 'aforo pico',
    };
    const direction = this.rankingSortDirection === 'asc'
      ? 'ascendente'
      : 'descendente';
    return `Ordenado por ${labels[this.rankingSortKey]} · ${direction}`;
  }

  setDistributionMetric(
    metric: DistributionMetric,
  ): void {
    if (this.distributionMetric === metric) {
      return;
    }

    this.distributionMetric = metric;
    if (this.dashboard) {
      this.buildDistributionModels(
        this.dashboard,
      );
    }
  }

  toggleRanking(): void {
    this.showFullRanking = !this.showFullRanking;
  }

  setRankingSort(key: RankingSortKey): void {
    if (this.rankingSortKey === key) {
      this.rankingSortDirection =
        this.rankingSortDirection === 'asc'
          ? 'desc'
          : 'asc';
      return;
    }

    this.rankingSortKey = key;
    this.rankingSortDirection =
      key === 'branch_name' || key === 'rank'
        ? 'asc'
        : 'desc';
  }

  rankingSortIndicator(key: RankingSortKey): string {
    if (this.rankingSortKey !== key) {
      return '↕';
    }
    return this.rankingSortDirection === 'asc'
      ? '↑'
      : '↓';
  }

  rankingPosition(row: AttendanceBranchRanking): number {
    const ranking = this.dashboard?.branch_ranking ?? [];
    const index = ranking.findIndex(
      (item) => item.branch_id === row.branch_id,
    );
    return index >= 0 ? index + 1 : 0;
  }

  private get sortedBranchRanking(): AttendanceBranchRanking[] {
    const ranking = this.dashboard?.branch_ranking ?? [];
    const originalPosition = new Map(
      ranking.map((row, index) => [row.branch_id, index]),
    );
    const direction =
      this.rankingSortDirection === 'asc' ? 1 : -1;

    return [...ranking].sort((left, right) => {
      let comparison = 0;

      switch (this.rankingSortKey) {
        case 'rank':
          comparison =
            (originalPosition.get(left.branch_id) ?? 0)
            - (originalPosition.get(right.branch_id) ?? 0);
          break;
        case 'branch_name':
          comparison = left.branch_name.localeCompare(
            right.branch_name,
            'es',
            { sensitivity: 'base' },
          );
          break;
        case 'unique_members':
          comparison =
            left.unique_members - right.unique_members;
          break;
        case 'peak_occupancy':
          comparison =
            left.peak_occupancy - right.peak_occupancy;
          break;
        case 'visits':
        default:
          comparison = left.visits - right.visits;
          break;
      }

      if (comparison === 0) {
        comparison = left.branch_name.localeCompare(
          right.branch_name,
          'es',
          { sensitivity: 'base' },
        );
      }

      return comparison * direction;
    });
  }

  get occupancyChartTitle(): string {
    if (!this.dateFrom || this.dateFrom === this.dateTo) {
      return 'Aforo durante el día';
    }
    return 'Aforo promedio por hora del día';
  }

  loadCatalogs(): void {
    this.loading = true;
    this.errorMessage = '';

    this.attendanceService.getCatalogs().subscribe({
      next: (catalogs) => {
        this.catalogs = catalogs;
        this.selectedAttendanceType =
          catalogs.default_attendance_type || 'SOCIO';
        this.summaryAttendanceType =
          this.selectedAttendanceType;

        if (catalogs.scope.fixed_branch_id !== null) {
          this.selectedBranchId =
            catalogs.scope.fixed_branch_id;
        }

        if (catalogs.latest_business_date) {
          this.dateFrom = this.monthStart(
            catalogs.latest_business_date,
          );
          this.dateTo = catalogs.latest_business_date;
          this.loadActiveView();
          return;
        }

        this.loading = false;
      },
      error: () => {
        this.loading = false;
        this.errorMessage =
          'No fue posible cargar los catálogos de Análisis Deportivo.';
      },
    });
  }

  applyFilters(): void {
    if (!this.dateFrom || !this.dateTo) {
      this.errorMessage =
        'Selecciona una fecha inicial y una fecha final.';
      return;
    }

    if (this.dateFrom > this.dateTo) {
      this.errorMessage =
        'La fecha inicial no puede ser posterior a la fecha final.';
      return;
    }

    this.loadActiveView();
  }

  setView(view: AttendanceDashboardView): void {
    if (view === 'operations') {
      return;
    }

    if (this.activeView === view) {
      return;
    }

    if (this.activeView === 'summary') {
      this.summaryAttendanceType =
        this.selectedAttendanceType;
    }

    this.clearRetentionResults();
    this.activeView = view;
    this.selectedAttendanceType =
      view === 'summary'
        ? this.summaryAttendanceType
        : 'SOCIO';
    this.errorMessage = '';
    this.loadActiveView();
  }

  onRegionChange(regionKey: string | null): void {
    this.selectedRegionKey = regionKey || null;
    if (this.isRetentionView) { this.clearRetentionResults(); }

    if (
      this.selectedBranchId !== null
      && !this.availableBranches.some(
        (branch) => branch.id === this.selectedBranchId,
      )
    ) {
      this.selectedBranchId = null;
    }
  }

  onBranchChange(branchId: number | null): void {
    this.selectedBranchId =
      branchId === null ? null : Number(branchId);
    if (this.isRetentionView) { this.clearRetentionResults(); }
  }

  openFrequencyBucket(key: string): void {
    const statuses: Record<
      string,
      AttendanceBaseHealthMemberStatus
    > = {
      ZERO: 'FREQUENCY_ZERO',
      LT_1: 'FREQUENCY_LT_1',
      FROM_1_TO_1_99: 'FREQUENCY_1_1_99',
      FROM_2_TO_2_99: 'FREQUENCY_2_2_99',
      GTE_3: 'FREQUENCY_GTE_3',
    };

    const status = statuses[key];
    if (status) {
      this.openBaseHealthDetail(status);
    }
  }

  openRecencyBucket(key: string): void {
    const statuses: Record<
      string,
      AttendanceBaseHealthMemberStatus
    > = {
      DAYS_0_7: 'RECENCY_0_7',
      DAYS_8_14: 'RECENCY_8_14',
      DAYS_15_21: 'RECENCY_15_21',
      DAYS_22_PLUS: 'RECENCY_22_PLUS',
      NO_RECORDED_VISIT: 'RECENCY_NO_RECORDED',
    };

    const status = statuses[key];
    if (status) {
      this.openBaseHealthDetail(status);
    }
  }

  openActivationBucket(key: string): void {
    const statuses: Record<
      string,
      AttendanceBaseHealthMemberStatus
    > = {
      SAME_DAY: 'ACTIVATION_SAME_DAY',
      DAYS_1_3: 'ACTIVATION_1_3',
      DAYS_4_7: 'ACTIVATION_4_7',
      DAYS_8_PLUS: 'ACTIVATION_8_PLUS',
      NO_FIRST_VISIT_RECORDED: (
        'ACTIVATION_NO_FIRST_VISIT'
      ),
      WITHIN_FIRST_7_DAYS: (
        'ACTIVATION_RECENT_NO_VISIT'
      ),
    };

    const status = statuses[key];
    if (status) {
      this.openBaseHealthDetail(status);
    }
  }

  openOtherActiveAccessDetail(
    item: AttendanceBaseHealthOtherAccessTariff,
  ): void {
    this.openBaseHealthDetail(
      'OTHER_ACTIVE_ACCESS',
      item.tariff,
    );
  }

  toggleOtherActiveAccessTariffs(): void {
    this.showAllOtherActiveAccessTariffs =
      !this.showAllOtherActiveAccessTariffs;
  }

  openMonthlyVisitsDetail(status: AttendanceMonthlyVisitStatus): void {
    const monthlyVisits = this.baseHealth?.monthly_visits;
    if (monthlyVisits) {
      this.openBaseHealthDetail(status, undefined, monthlyVisits.date_from);
    }
  }

  private clearRisk(): void {
    ++this.riskRequestId;
    this.risk = null;
    this.riskFilters = null;
    this.riskLoading = false;
    this.riskLoaded = false;
    this.riskError = '';
  }

  private clearCohort(): void {
    ++this.cohortRequestId;
    this.cohort = null;
    this.cohortFilters = null;
    this.cohortLoading = false;
    this.cohortError = '';
  }

  private clearRetentionResults(): void {
    this.clearRisk();
    this.clearCohort();
  }

  setRiskDate(value: string): void {
    this.riskDate = value;
    this.clearRisk();
  }

  setCohortDate(value: string): void {
    this.cohortDate = value;
    this.clearCohort();
  }

  setCohortEndDate(value: string): void {
    this.cohortEndDate = value;
    this.clearCohort();
  }

  private isAvailableCutoff(value: string): boolean {
    const latest = this.catalogs?.latest_business_date;
    return Boolean(latest && /^\d{4}-\d{2}-\d{2}$/.test(value)
      && Number.isFinite(Date.parse(value)) && value <= latest);
  }

  get canLoadRisk(): boolean {
    return this.isRetentionView && this.isAvailableCutoff(this.riskDate) && !this.riskLoading;
  }

  get cohortDays(): number {
    return (Date.parse(this.cohortEndDate) - Date.parse(this.cohortDate)) / 86400000;
  }

  get cohortValidation(): string {
    if (!this.isAvailableCutoff(this.cohortDate) || !this.isAvailableCutoff(this.cohortEndDate)) {
      return 'Selecciona dos cortes con datos disponibles.';
    }
    if (this.cohortDays < 1 || this.cohortDays > 30) {
      return 'La evaluación debe estar entre 1 y 30 días después de la detección.';
    }
    return '';
  }

  get canLoadCohort(): boolean {
    return this.isRetentionView && !this.cohortValidation && !this.cohortLoading;
  }

  private retentionRequest(dateFrom: string, dateTo: string): AttendanceBaseHealthRequest {
    return {dateFrom, dateTo, branchId: this.selectedBranchId, regionKey: this.selectedRegionKey};
  }

  loadRetentionRisk(): void {
    if (!this.canLoadRisk) { return; }
    this.clearRisk();
    const requestId = this.riskRequestId;
    const filters = this.retentionRequest(this.riskDate, this.riskDate);
    this.riskLoading = true;
    this.attendanceService.getRetentionRisk(filters).subscribe({
      next: (risk) => {
        if (requestId !== this.riskRequestId || !this.isRetentionView) { return; }
        this.risk = risk;
        this.riskFilters = filters;
        this.riskLoaded = true;
        this.riskLoading = false;
      },
      error: (error) => {
        if (requestId !== this.riskRequestId || !this.isRetentionView) { return; }
        this.riskLoading = false;
        this.riskError = error?.error?.detail || 'No fue posible consultar candidatos.';
      },
    });
  }

  loadRetentionCohort(): void {
    if (!this.canLoadCohort) { return; }
    this.clearCohort();
    const requestId = this.cohortRequestId;
    const filters = this.retentionRequest(this.cohortDate, this.cohortEndDate);
    this.cohortLoading = true;
    this.attendanceService.getRetentionCohort(filters).subscribe({
      next: (cohort) => {
        if (requestId !== this.cohortRequestId || !this.isRetentionView) { return; }
        this.cohort = cohort;
        this.cohortFilters = filters;
        this.cohortLoading = false;
      },
      error: (error) => {
        if (requestId !== this.cohortRequestId || !this.isRetentionView) { return; }
        this.cohortLoading = false;
        this.cohortError = error?.error?.detail || 'No fue posible consultar la cohorte.';
      },
    });
  }

  openRetentionDetail(status: AttendanceRetentionStatus): void {
    if (this.risk && this.riskFilters) {
      this.openScopedHealthDetail(status, {
        ...this.riskFilters, dateFrom: this.risk.date_from, dateTo: this.risk.date_to,
      });
    }
  }

  openRetentionCohortDetail(status: AttendanceRetentionCohortStatus): void {
    if (this.cohort && this.cohortFilters) {
      this.openScopedHealthDetail(status, {
        ...this.cohortFilters, dateFrom: this.cohort.date_from, dateTo: this.cohort.date_to,
      });
    }
  }

  private previousCohortDate(cutoff: string): string {
    const value = new Date(cutoff + 'T00:00:00Z');
    value.setUTCDate(value.getUTCDate() > 15 ? 15 : 0);
    return value.toISOString().slice(0, 10);
  }

  formatDecimal(value: number): string {
    return new Intl.NumberFormat('es-MX', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value || 0);
  }

  openBaseHealthDetail(
    status: AttendanceBaseHealthMemberStatus,
    tariff?: string,
    dateFrom?: string,
  ): void {
    const filters = this.baseHealth?.filters;
    if (
      !filters?.date_from
      || !filters.date_to
    ) {
      return;
    }

    this.openScopedHealthDetail(status, {
      dateFrom: dateFrom ?? filters.date_from, dateTo: filters.date_to,
      branchId: filters.branch_id, regionKey: filters.region_key,
    }, tariff);
  }

  private openScopedHealthDetail(
    status: AttendanceBaseHealthMemberStatus,
    filters: AttendanceBaseHealthRequest,
    tariff?: string,
  ): void {
    this.dialog.open(
      AttendanceBaseHealthDetailDialogComponent,
      {
        width: '96vw',
        maxWidth: '1200px',
        height: '82vh',
        data: {
          ...filters,
          status,
          tariff: tariff ?? null,
        },
      },
    );
  }

  openVisitsDetail(): void {
    this.openDetail('visits');
  }

  openUniqueMembersDetail(): void {
    this.openDetail('unique_members');
  }

  openPeakOccupancyDetail(): void {
    this.openDetail('peak_occupancy');
  }

  openDurationDetail(): void {
    this.openDetail('duration');
  }

  openOccupancyIntervalDetail(
    minute: number,
  ): void {
    this.openDetail(
      'occupancy_interval',
      { minute },
    );
  }

  openEntriesHourDetail(
    hour: number,
  ): void {
    this.openDetail(
      'entries_hour',
      { hour },
    );
  }

  openAgeBucketDetail(
    ageBucket: string,
  ): void {
    this.openDetail(
      this.distributionMetric === 'unique_members'
        ? 'unique_members'
        : 'age_bucket',
      { ageBucket },
    );
  }

  openAttendanceTypeDetail(
    attendanceType: string,
  ): void {
    this.openDetail(
      this.distributionMetric === 'unique_members'
        ? 'unique_members'
        : 'attendance_type',
      { attendanceType },
    );
  }

  openBranchVisitsDetail(
    branchId: number,
  ): void {
    this.openDetail(
      'visits',
      { branchId },
    );
  }

  openBranchUniqueDetail(
    branchId: number,
  ): void {
    this.openDetail(
      'unique_members',
      { branchId },
    );
  }

  openBranchPeakDetail(
    branchId: number,
  ): void {
    this.openDetail(
      'peak_occupancy',
      { branchId },
    );
  }

  private openDetail(
    metric: string,
    overrides: Partial<AttendanceDetailRequest> = {},
  ): void {
    const filters = this.dashboard?.filters;
    if (
      !filters?.date_from
      || !filters.date_to
    ) {
      return;
    }

    const data: AttendanceDetailRequest = {
      metric,
      dateFrom: filters.date_from,
      dateTo: filters.date_to,
      branchId: filters.branch_id,
      regionKey: filters.region_key,
      attendanceType: filters.attendance_type,
      ...overrides,
    };

    this.dialog.open(
      AttendanceDetailDialogComponent,
      {
        width: '96vw',
        maxWidth: '1500px',
        height: '86vh',
        data,
      },
    );
  }

  formatPercent(
    value: number | null | undefined,
  ): string {
    return new Intl.NumberFormat('es-MX', {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    }).format(Number(value ?? 0)) + '%';
  }

  formatNumber(value: number | null | undefined): string {
    return this.numberFormatter.format(
      Number(value ?? 0),
    );
  }

  formatDuration(
    seconds: number | null | undefined,
  ): string {
    if (seconds === null || seconds === undefined) {
      return '—';
    }

    const totalMinutes = Math.round(seconds / 60);
    const hours = Math.floor(totalMinutes / 60);
    const minutes = totalMinutes % 60;

    if (hours <= 0) {
      return `${minutes} min`;
    }

    return minutes
      ? `${hours} h ${minutes} min`
      : `${hours} h`;
  }

  formatMinute(
    minute: number | null | undefined,
  ): string {
    if (minute === null || minute === undefined) {
      return '—';
    }

    const hour = Math.floor(minute / 60);
    const minutes = minute % 60;
    return `${String(hour).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`;
  }

  formatDate(value: string | null): string {
    if (!value) {
      return '—';
    }

    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) {
      return value;
    }

    return `${match[3]}/${match[2]}/${match[1]}`;
  }

  attendanceTypeLabel(value: string): string {
    return value === '__ALL__'
      ? 'Todo el público'
      : value;
  }

  qualityTotal(): number {
    const quality = this.dashboard?.data_quality;
    if (!quality) {
      return 0;
    }

    return (
      quality.open
      + quality.cross_day
      + quality.invalid_time
      + quality.unresolved_branch
      + quality.non_operational_excluded
    );
  }

  private loadActiveView(): void {
    if (this.isRetentionView) {
      ++this.activeViewRequestId;
      this.loading = false;
      const latest = this.catalogs?.latest_business_date;
      if (latest) {
        this.riskDate ||= latest;
        this.cohortEndDate ||= latest;
        this.cohortDate ||= this.previousCohortDate(this.cohortEndDate);
      }
      this.loadRetentionRisk();
      return;
    }
    if (this.activeView === 'base-health') {
      this.loadBaseHealth();
      return;
    }

    this.loadDashboard();
  }

  private loadBaseHealth(): void {
    const requestId = ++this.activeViewRequestId;
    this.loading = true;
    this.errorMessage = '';

    this.attendanceService.getBaseHealth({
      dateFrom: this.dateFrom,
      dateTo: this.dateTo,
      branchId: this.selectedBranchId,
      regionKey: this.selectedRegionKey,
    }).subscribe({
      next: (baseHealth) => {
        if (requestId !== this.activeViewRequestId) {
          return;
        }

        this.baseHealth = baseHealth;
        this.showAllOtherActiveAccessTariffs = false;
        this.loading = false;
      },
      error: (error) => {
        if (requestId !== this.activeViewRequestId) {
          return;
        }

        this.loading = false;
        this.errorMessage =
          error?.error?.detail
          || 'No fue posible consultar Salud de la base.';
      },
    });
  }

  private loadDashboard(): void {
    const requestId = ++this.activeViewRequestId;
    this.loading = true;
    this.errorMessage = '';

    this.attendanceService.getDashboard({
      dateFrom: this.dateFrom,
      dateTo: this.dateTo,
      branchId: this.selectedBranchId,
      regionKey: this.selectedRegionKey,
      attendanceType: this.selectedAttendanceType,
    }).subscribe({
      next: (dashboard) => {
        if (requestId !== this.activeViewRequestId) {
          return;
        }

        this.dashboard = dashboard;
        this.showFullRanking = false;
        this.rankingSortKey = 'visits';
        this.rankingSortDirection = 'desc';
        this.buildPresentationModels(dashboard);
        this.loading = false;
      },
      error: (error) => {
        if (requestId !== this.activeViewRequestId) {
          return;
        }

        this.loading = false;
        this.errorMessage =
          error?.error?.detail
          || 'No fue posible consultar Aforo y Asistencia.';
      },
    });
  }

  private buildPresentationModels(
    dashboard: AttendanceDashboard,
  ): void {
    this.occupancyChart = this.buildOccupancyChart(
      dashboard.occupancy_profile,
    );
    this.hourBars = this.buildHourBars(
      dashboard.entries_by_hour,
    );
    this.buildDistributionModels(
      dashboard,
    );
  }

  private buildOccupancyChart(
    rows: AttendanceInterval[],
  ): OccupancyChartModel | null {
    if (!rows.length) {
      return null;
    }

    const width = 1040;
    const height = 310;
    const plotX = 58;
    const plotY = 20;
    const plotWidth = width - plotX - 24;
    const plotHeight = height - plotY - 44;
    const maxValue = Math.max(
      1,
      ...rows.map((row) => row.occupancy),
    );

    const pointItems = rows.map(
      (row, index): OccupancyChartPoint => {
        const ratio = rows.length <= 1
          ? 0
          : index / (rows.length - 1);
        const x = plotX + ratio * plotWidth;
        const y =
          plotY
          + plotHeight
          - (row.occupancy / maxValue) * plotHeight;

        return {
          x,
          y,
          value: row.occupancy,
          minute: row.minute,
          label: this.formatMinute(row.minute),
        };
      },
    );

    const points = pointItems
      .map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`)
      .join(' ');

    const xTicks = rows
      .filter((_, index) => index % 8 === 0)
      .map((row, tickIndex, filteredRows) => {
        const originalIndex = rows.findIndex(
          (candidate) => candidate.minute === row.minute,
        );
        const ratio = rows.length <= 1
          ? 0
          : originalIndex / (rows.length - 1);

        return {
          x: plotX + ratio * plotWidth,
          label: this.formatMinute(row.minute),
        };
      });

    const yTicks = [0, 0.25, 0.5, 0.75, 1].map(
      (ratio) => ({
        y: plotY + plotHeight - ratio * plotHeight,
        label: this.formatNumber(
          Math.round(maxValue * ratio),
        ),
      }),
    );

    return {
      width,
      height,
      plotX,
      plotY,
      plotWidth,
      plotHeight,
      points,
      pointItems,
      xTicks,
      yTicks,
    };
  }

  private buildHourBars(
    rows: AttendanceHour[],
  ): HourBarModel[] {
    const maxValue = Math.max(
      1,
      ...rows.map((row) => row.entries),
    );

    return rows.map((row) => ({
      hour: row.hour,
      label: `${String(row.hour).padStart(2, '0')}:00`,
      entries: row.entries,
      heightPercent:
        (row.entries / maxValue) * 100,
    }));
  }

  private buildDistributionModels(
    dashboard: AttendanceDashboard,
  ): void {
    this.ageBars = this.buildAgeBars(
      dashboard.age_distribution,
    );
    this.attendanceTypeBars =
      this.buildAttendanceTypeBars(
        dashboard.attendance_type_distribution,
      );
  }

  private buildAgeBars(
    rows: AttendanceAgeBucket[],
  ): AgeBarModel[] {
    const values = rows.map(
      (row) => this.distributionValue(row),
    );
    const maxValue = Math.max(
      1,
      ...values,
    );

    return rows.map((row) => {
      const value = this.distributionValue(
        row,
      );
      return {
        label: row.label,
        value,
        widthPercent:
          (value / maxValue) * 100,
      };
    });
  }

  private buildAttendanceTypeBars(
    rows: AttendanceTypeDistribution[],
  ): AttendanceTypeBarModel[] {
    return rows
      .map((row) => ({
        attendanceType:
          row.attendance_type,
        label: this.attendanceTypeLabel(
          row.attendance_type,
        ),
        value: this.distributionValue(
          row,
        ),
      }))
      .sort(
        (left, right) =>
          right.value - left.value
          || left.label.localeCompare(
            right.label,
            'es',
            { sensitivity: 'base' },
          ),
      );
  }

  private distributionValue(
    row: {
      visits: number;
      unique_members: number;
    },
  ): number {
    return this.distributionMetric
      === 'unique_members'
      ? row.unique_members
      : row.visits;
  }

  private monthStart(
    isoDate: string,
  ): string {
    const match =
      /^(\d{4})-(\d{2})-\d{2}$/
        .exec(isoDate);

    if (!match) {
      return isoDate;
    }

    return `${match[1]}-${match[2]}-01`;
  }
}
