import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';
import { CohortRow, ConsumptionReport, MarketingIVentasConsumptionService } from './marketing-iventas-consumption.service';

@Component({
  selector: 'app-marketing-iventas-consumption',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './marketing-iventas-consumption.component.html',
  styleUrls: ['./marketing-iventas-consumption.component.css'],
})
export class MarketingIVentasConsumptionComponent implements OnInit, OnDestroy {
  from = '';
  to = '';
  today = '';
  report: ConsumptionReport | null = null;
  busy = false;
  error = '';
  dimension = 'sucursal_canon';
  readonly dimensions = [
    { key: 'sucursal_canon', label: 'Sucursal' }, { key: 'template_name', label: 'Plantilla' },
    { key: 'purpose', label: 'Finalidad' }, { key: 'source', label: 'Origen' },
    { key: 'automation_job', label: 'Automatizacion' },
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
    this.error = '';
    const days = (Date.parse(this.to) - Date.parse(this.from)) / 86400000 + 1;
    if (!Number.isFinite(days) || days < 1 || days > 31 || this.from < '2026-09-01' || this.to > this.today) {
      this.error = 'Selecciona un periodo valido de hasta 31 dias, desde septiembre de 2026.';
      this.busy = false;
      return;
    }
    this.busy = true;
    this.request = this.service.getReport(this.from, this.to).subscribe({
      next: report => { this.report = report; this.busy = false; },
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
  get rows(): CohortRow[] {
    return [...(this.report?.suite.dimensions[this.dimension] ?? [])].sort((a, b) => b.received - a.received);
  }
  rowName(key: string): string {
    return ({ UNATTRIBUTED: 'Sin automatizacion identificada',
      cobranza_recurrente_rechazados: 'Cobranza recurrente',
      'reports.churn_mensual_iventas': 'Churn',
      'reports.retention_iventas': 'Retencion'
    } as Record<string,string>)[key] ?? key;
  }
  categoryName(category: string): string {
    return ({ marketing: 'Marketing', marketingLite: 'Marketing Lite', utility: 'Utility', authentication: 'Autenticacion', service: 'Servicio' } as Record<string,string>)[category] ?? category;
  }
}
