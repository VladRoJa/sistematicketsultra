import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnDestroy, OnInit, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { Subject, takeUntil } from 'rxjs';
import {
  EquivalentConfiguration, EquivalentPreview, EquivalentChange, EquivalentAuditPage,
  TrackKpiDesempenoService,
} from '../services/track-kpi-desempeno.service';

@Component({
  selector: 'app-track-equivalent-config', standalone: true,
  imports: [CommonModule, FormsModule, MatButtonModule],
  templateUrl: './track-equivalent-config.component.html',
  styleUrls: ['./track-equivalent-config.component.css'],
})
export class TrackEquivalentConfigComponent implements OnInit, OnDestroy {
  @Output() saved = new EventEmitter<void>();
  @Output() closed = new EventEmitter<void>();
  config: EquivalentConfiguration | null = null;
  preview: EquivalentPreview | null = null;
  audit: EquivalentAuditPage | null = null;
  operation: EquivalentChange['operation'] = 'factor';
  categoryId: number | null = null;
  provider = 'totalpass';
  key = '';
  name = '';
  active = true;
  divisor = '';
  effectiveMonth = '';
  branches: string[] = [];
  reason = '';
  error = '';
  busy = false;
  confirmation = false;
  private readonly destroy$ = new Subject<void>();

  constructor(private readonly service: TrackKpiDesempenoService) {}
  ngOnInit(): void { this.load(); }
  ngOnDestroy(): void { this.destroy$.next(); this.destroy$.complete(); }
  invalidate(): void { this.preview = null; this.confirmation = false; }
  categoryChanged(): void {
    this.invalidate();
    const category = this.config?.categories.find(c => c.id === this.categoryId);
    this.name = category?.name || '';
    this.active = category?.active ?? true;
  }
  categoryName(id: number): string { return this.config?.categories.find(c => c.id === id)?.name || String(id); }
  get valid(): boolean {
    if (!this.reason.trim() || this.reason.length > 2000) { return false; }
    if (this.operation === 'category_create') {
      return /^[a-z0-9_]{1,64}$/.test(this.key) && !!this.name.trim() && this.name.trim().length <= 120;
    }
    if (!this.categoryId) { return false; }
    if (this.operation === 'category_update') { return !!this.name.trim() && this.name.trim().length <= 120; }
    if (!/^\d{4}-\d{2}$/.test(this.effectiveMonth) || this.effectiveMonth < '2025-01') { return false; }
    if (this.operation === 'assignment') {
      return this.branches.length > 0 && this.config?.categories.find(c => c.id === this.categoryId)?.active === true;
    }
    return /^\d{1,8}(\.\d{1,4})?$/.test(String(this.divisor)) && Number(this.divisor) > 0 && Number(this.divisor) <= 99999999.9999;
  }
  private load(): void {
    this.busy = true;
    this.service.getFactorConfiguration().pipe(takeUntil(this.destroy$)).subscribe({
      next: config => { this.config = config; this.busy = false; this.loadAudit(); },
      error: error => this.failed(error),
    });
  }
  loadAudit(before?: number): void {
    this.service.getFactorAudit(before).pipe(takeUntil(this.destroy$)).subscribe({
      next: page => { this.audit = before && this.audit ? { ...page, items: [...this.audit.items, ...page.items] } : page; },
      error: error => this.failed(error),
    });
  }
  moreAudit(): void { if (this.audit?.next_before) { this.loadAudit(this.audit.next_before); } }
  previewChange(): void {
    if (!this.valid || this.busy) { return; }
    this.invalidate(); this.busy = true; this.error = '';
    const base = { reason: this.reason };
    let change: EquivalentChange;
    if (this.operation === 'category_create') {
      change = { ...base, operation: 'category_create', provider: this.provider, key: this.key, name: this.name };
    } else if (this.operation === 'category_update') {
      change = { ...base, operation: 'category_update', category_id: this.categoryId!, name: this.name, active: this.active };
    } else if (this.operation === 'factor') {
      change = { ...base, operation: 'factor', category_id: this.categoryId!, divisor: String(this.divisor), effective_from: `${this.effectiveMonth}-01` };
    } else {
      change = { ...base, operation: 'assignment', category_id: this.categoryId!, branches: this.branches, effective_from: `${this.effectiveMonth}-01` };
    }
    this.service.previewFactorChange(change).pipe(takeUntil(this.destroy$)).subscribe({
      next: preview => { this.preview = preview; this.busy = false; }, error: error => this.failed(error),
    });
  }
  confirm(): void {
    if (!this.preview || !this.confirmation || this.busy) { return; }
    this.busy = true; this.error = '';
    this.service.confirmFactorChange(this.preview.token).pipe(takeUntil(this.destroy$)).subscribe({
      next: () => { this.invalidate(); this.load(); this.saved.emit(); }, error: error => { this.invalidate(); this.failed(error); },
    });
  }
  private failed(error: { error?: { message?: string } }): void {
    this.error = error.error?.message || 'No fue posible consultar o guardar los factores.'; this.busy = false;
  }
}
