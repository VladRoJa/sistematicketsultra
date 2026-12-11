import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';
import { BarChart, PieChart } from 'echarts/charts';
import { AriaComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import * as echarts from 'echarts/core';
import { EChartsOption } from 'echarts';
import { CanvasRenderer } from 'echarts/renderers';
import { NgxEchartsDirective, provideEchartsCore } from 'ngx-echarts';
import { CohortRow, ConsumptionReport, CostScenario, FixReference, MonthlyConsumption, MarketingIVentasConsumptionService } from './marketing-iventas-consumption.service';

echarts.use([BarChart, PieChart, AriaComponent, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer]);

type Metric = 'total_usd' | 'subtotal_usd' | 'billable_quantity' | 'free_quantity';
type RankMetric = 'cost' | 'received';

@Component({
  selector: 'app-marketing-iventas-consumption',
  standalone: true,
  imports: [CommonModule, FormsModule, NgxEchartsDirective],
  providers: [provideEchartsCore({ echarts })],
  templateUrl: './marketing-iventas-consumption.component.html',
  styleUrls: ['./marketing-iventas-consumption.component.css'],
})
export class MarketingIVentasConsumptionComponent implements OnInit, OnDestroy {
  from = '';
  to = '';
  today = '';
  selectedFrom = '';
  selectedTo = '';
  report: ConsumptionReport | null = null;
  busy = false;
  error = '';
  currency: 'MXN' | 'USD' = 'MXN';
  dimension = 'accounts';
  metric: Metric = 'total_usd';
  trendWindow = 'all';
  rankMetric: RankMetric = 'cost';
  costBasis: 'observed' | 'requested' = 'observed';
  search = '';
  showAll = false;
  trendOption: EChartsOption = {};
  categoryOption: EChartsOption = {};
  rankOption: EChartsOption = {};
  readonly metrics: { key: Metric; label: string }[] = [
    { key: 'total_usd', label: 'Total con IVA' }, { key: 'subtotal_usd', label: 'Subtotal' },
    { key: 'billable_quantity', label: 'Cobrados' }, { key: 'free_quantity', label: 'Gratuitos' },
  ];
  readonly categories = ['#e96d22', '#edb45b', '#218a78', '#728299', '#9c91ba'];
  readonly dimensions = [
    { key: 'accounts', label: 'Cuenta iVentas' }, { key: 'sucursal_canon', label: 'Sucursal Suite' }, { key: 'template_name', label: 'Plantilla' },
    { key: 'purpose', label: 'Finalidad' }, { key: 'source', label: 'Origen' },
    { key: 'automation_job', label: 'Automatización' },
  ];
  private request?: Subscription;

  constructor(private readonly service: MarketingIVentasConsumptionService) {}

  ngOnInit(): void {
    const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Mexico_City', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date());
    const value = (type: string) => parts.find(p => p.type === type)?.value ?? '';
    this.today = value('year') + '-' + value('month') + '-' + value('day');
    this.from = this.today.slice(0, 7) + '-01';
    this.to = this.today;
    this.load();
  }
  ngOnDestroy(): void { this.request?.unsubscribe(); }
  load(): void {
    this.request?.unsubscribe();
    this.report = null;
    this.search = '';
    this.showAll = false;
    this.error = '';
    const days = (Date.parse(this.to) - Date.parse(this.from)) / 86400000 + 1;
    if (!Number.isFinite(days) || days < 1 || days > 31 || this.from < '2026-09-01' || this.to > this.today) {
      this.error = 'Selecciona un periodo valido de hasta 31 dias, desde septiembre de 2026.';
      this.busy = false;
      return;
    }
    this.busy = true;
    this.selectedFrom = this.from;
    this.selectedTo = this.to;
    this.request = this.service.getReport(this.from, this.to).subscribe({
      next: report => { this.report = report; this.busy = false; this.refreshCharts(); },
      error: err => { this.error = err?.status === 403 ? 'No tienes acceso a consumo iVentas.' : 'No se pudo consultar el reporte.'; this.busy = false; },
    });
  }
  previousMonth(): void {
    const current = new Date(this.today.slice(0, 7) + '-01T00:00:00Z');
    const end = new Date(current.getTime() - 86400000);
    this.to = end.toISOString().slice(0, 10);
    this.from = this.to.slice(0, 7) + '-01';
    this.load();
  }
  currentMonth(): void {
    this.from = this.today.slice(0, 7) + '-01';
    this.to = this.today;
    this.load();
  }

  selectPeriod(period: MonthlyConsumption): void {
    this.from = period.from;
    this.to = period.to;
    this.load();
  }

  get monthly(): MonthlyConsumption[] { return this.report?.history?.monthly ?? []; }
  get latestCurrent(): MonthlyConsumption | undefined {
    return this.monthly.find(p => p.from === this.today.slice(0, 7) + '-01');
  }
  get trendPeriods(): MonthlyConsumption[] {
    if (this.trendWindow !== '3') return this.monthly;
    const month = new Date(this.today.slice(0, 7) + '-01T00:00:00Z');
    month.setUTCMonth(month.getUTCMonth() - 2);
    return this.monthly.filter(p => p.from >= month.toISOString().slice(0, 10));
  }

  monthName(period: MonthlyConsumption): string {
    const month = new Intl.DateTimeFormat('es-MX', { month: 'short', year: '2-digit', timeZone: 'UTC' })
      .format(new Date(period.from + 'T00:00:00Z'));
    return month + (period.closed && period.complete ? '' : ' · ' + period.to.slice(8));
  }
  periodState(period: MonthlyConsumption): string {
    return !period.complete ? 'Incompleto' : period.closed ? 'Cerrado' : 'Parcial';
  }
  get change(): { absolute: number; percent: number | null } | null {
    const h = this.report?.history;
    if (!h?.comparable || !h.previous || !h.selected) return null;
    const current = this.convertMoney(h.selected.total_usd, h.selected.fx ?? null);
    const previous = this.convertMoney(h.previous.total_usd, h.previous.fx ?? null);
    if (current === null || previous === null) return null;
    return { absolute: current - previous, percent: previous > 0 ? (current - previous) / previous * 100 : null };
  }
  get coverage(): number | null {
    const t = this.report?.suite.totals;
    return t && t.received > 0 ? (this.scenario(t)?.estimated_received ?? 0) / t.received * 100 : null;
  }
  scenario(row: {cost_scenario?: CostScenario; observed_cost_scenario?: CostScenario}): CostScenario | undefined {
    return this.costBasis === 'observed' ? row.observed_cost_scenario : row.cost_scenario;
  }
  costText(s: CostScenario | undefined): string {
    if (!s || s.low_usd === null || s.high_usd === null) return 'Sin estimación';
    if (this.currency === 'MXN' && !this.report?.fx) return 'FIX pendiente';
    const fmt = (v: string) => this.money(v);
    return s.low_usd === s.high_usd ? fmt(s.low_usd) : fmt(s.low_usd) + ' – ' + fmt(s.high_usd);
  }
  setCurrency(currency: 'MXN' | 'USD'): void {
    this.currency = currency;
    this.refreshCharts();
  }
  get hasCurrencyRate(): boolean { return this.currency === 'USD' || !!this.report?.fx; }
  get missingTrendRates(): boolean {
    return this.currency === 'MXN' && this.trendPeriods.some(p => !p.fx);
  }
  convertMoney(value: string | number | null | undefined, fx: FixReference | null = this.report?.fx ?? null): number | null {
    if (value == null) return null;
    const rate = this.currency === 'USD' ? 1 : Number(fx?.rate ?? NaN);
    const amount = Number(value);
    return Number.isFinite(rate) && rate > 0 && Number.isFinite(amount) ? amount * rate : null;
  }
  formatConverted(value: number | null): string {
    if (value === null || !Number.isFinite(value)) return 'N/D';
    return value.toLocaleString('es-MX', {style:'currency',currency:this.currency,currencyDisplay:'narrowSymbol',
      minimumFractionDigits:2,maximumFractionDigits:2});
  }
  money(value: string | number | null | undefined): string {
    return this.formatConverted(this.convertMoney(value));
  }
  get automations(): CohortRow[] {
    return (this.report?.suite.dimensions['automation_job'] ?? []).filter(row => row.key !== 'UNATTRIBUTED');
  }
  get unattributed(): CohortRow | undefined {
    return this.report?.suite.dimensions['automation_job']?.find(row => row.key === 'UNATTRIBUTED');
  }
  get categoryRows() {
    return [...(this.report?.provider?.reported_consumption.categories ?? [])].sort((a,b) => Number(b.cost_usd)-Number(a.cost_usd));
  }
  categoryShare(cost: string): number {
    const sum = Number(this.report?.provider?.reported_consumption.subtotal_usd ?? 0);
    return sum > 0 ? Number(cost) / sum * 100 : 0;
  }
  get accountRows() {
    const q = this.search.trim().toLowerCase();
    return [...(this.report?.provider?.branches ?? [])]
      .filter(b => !q || b.label.toLowerCase().includes(q) || b.codes.some(c => c.toLowerCase().includes(q)))
      .sort((a,b) => (this.rankMetric === 'cost' ? Number(b.consumption?.total_usd ?? -1) - Number(a.consumption?.total_usd ?? -1)
        : (b.consumption?.billable_quantity ?? -1) - (a.consumption?.billable_quantity ?? -1)));
  }
  get rows(): CohortRow[] {
    const q = this.search.trim().toLowerCase();
    return [...(this.report?.suite.dimensions[this.dimension] ?? [])]
      .filter(r => !q || this.rowName(r.key).toLowerCase().includes(q) || r.key.toLowerCase().includes(q))
      .sort((a, b) => this.rankMetric === 'cost'
        ? Number(this.scenario(b)?.high_usd ?? -1) - Number(this.scenario(a)?.high_usd ?? -1)
        : b.received - a.received);
  }
  get visibleRows(): CohortRow[] { return this.showAll ? this.rows : this.rows.slice(0,10); }
  get visibleAccounts() { return this.showAll ? this.accountRows : this.accountRows.slice(0,10); }
  get rankDescription(): string {
    if (this.dimension === "accounts") return this.rankMetric === "cost" ? "Costo real por cuenta emisora, con IVA" : "Mensajes cobrados por cuenta emisora";
    return this.rankMetric === "cost" ? "Cohorte Suite: costo estimado m\u00e1ximo, antes de IVA" : "Mensajes recibidos de Suite Ultra";
  }
  get totalRankRows(): number { return this.dimension === 'accounts' ? this.accountRows.length : this.rows.length; }

  selectDimension(key: string): void { this.dimension = key; this.search = ''; this.showAll = false; this.refreshRank(); }
  setMetric(key: Metric): void { this.metric = key; this.refreshTrend(); }
  setTrendWindow(key: string): void { this.trendWindow = key; this.refreshTrend(); }
  setRankMetric(key: RankMetric): void { this.rankMetric = key; this.refreshRank(); }
  setCostBasis(key: 'observed' | 'requested'): void { this.costBasis = key; this.refreshRank(); }
  onSearch(value: string): void { this.search = value; this.refreshRank(); }
  onTrendClick(event: {dataIndex?: number}): void {
    const p = this.trendPeriods[event.dataIndex ?? -1];
    if (p) this.selectPeriod(p);
  }

  private refreshCharts(): void { this.refreshTrend(); this.refreshCategory(); this.refreshRank(); }
  private refreshTrend(): void {
    const money = this.metric === 'total_usd' || this.metric === 'subtotal_usd';
    const periods = this.trendPeriods;
    this.trendOption = {
      aria: {enabled: true}, grid: {left: 12, right: 18, top: 22, bottom: 12, containLabel: true},
      tooltip: {trigger: 'axis', valueFormatter: v => v == null || v === '-' ? 'N/D' : money ? this.formatConverted(Number(v)) + ' ' + this.currency : Number(v).toLocaleString('es-MX')},
      xAxis: {type: 'category', data: periods.map(p => this.monthName(p)), axisLabel: {interval: 0, rotate: periods.length > 7 ? 30 : 0}},
      yAxis: {type: 'value', name: money ? this.currency : 'Mensajes', splitLine: {lineStyle: {color: '#e7ebef'}}},
      series: [{type:'bar', name: this.metrics.find(m=>m.key===this.metric)?.label, barMaxWidth: 52,
        data: periods.map(p => ({value: money ? this.convertMoney(p[this.metric], p.fx ?? null) : Number(p[this.metric]), itemStyle: {color: p.closed && p.complete ? '#db6d27' : '#a8b3c2', borderRadius:[4,4,0,0]}}))}]
    };
  }
  private refreshCategory(): void {
    this.categoryOption = {
      aria: {enabled:true}, color: this.categories,
      tooltip: {trigger:'item', valueFormatter: v => this.formatConverted(v == null ? null : Number(v)) + ' ' + this.currency},
      series: [{type:'pie', radius:['55%','79%'], center:['50%','50%'], label:{show:false}, stillShowZeroSum:false,
        data:this.categoryRows.map(c=>({name:this.categoryName(c.category),value:this.convertMoney(c.cost_usd)}))}]
    };
  }
  private refreshRank(): void {
    const list = this.dimension === 'accounts'
      ? this.accountRows.slice(0,10).map(b=>({name:b.label,value:this.rankMetric==='cost'? (b.consumption ? this.convertMoney(b.consumption.total_usd) : null) : b.consumption?.billable_quantity ?? null}))
      : this.rows.slice(0,10).map(r=>({name:this.rowName(r.key),value:this.rankMetric==='cost' ? (this.scenario(r)?.high_usd == null ? null : this.convertMoney(this.scenario(r)?.high_usd)) : r.received}));
    const items = list.reverse();
    this.rankOption = {
      aria:{enabled:true}, grid:{left:12,right:18,top:10,bottom:12,containLabel:true},
      tooltip:{trigger:'axis', valueFormatter: v => v == null || v === '-' ? 'N/D' : this.rankMetric === 'cost' ? this.formatConverted(Number(v)) + ' ' + this.currency : Number(v).toLocaleString('es-MX')}, xAxis:{type:'value',name:this.rankMetric === 'cost' ? this.currency : '',splitLine:{lineStyle:{color:'#e7ebef'}}},
      yAxis:{type:'category',data:items.map(r=>r.name),axisLabel:{width:160,overflow:'truncate'}},
      series:[{type:'bar',data:items.map(r=>r.value),itemStyle:{color:'#218a78',borderRadius:[0,4,4,0]},barMaxWidth:18}]
    };
  }
  rowName(key: string): string {
    return ({ UNATTRIBUTED: 'Sin automatización identificada',
      cobranza_recurrente_rechazados: 'Cobranza recurrente',
      'reports.churn_mensual_iventas': 'Churn',
      'reports.retention_iventas': 'Retención'
    } as Record<string,string>)[key] ?? key;
  }
  categoryName(category: string): string {
    return ({ marketing: 'Marketing', marketingLite: 'Marketing Lite', utility: 'Utility', authentication: 'Autenticación', service: 'Servicio' } as Record<string,string>)[category] ?? category;
  }
}
