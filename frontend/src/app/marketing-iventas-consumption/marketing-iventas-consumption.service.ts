import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { environment } from 'src/environments/environment';

export interface CategoryConsumption {
  category: string; quantity: number; billable_quantity: number; free_quantity: number; cost_usd: string;
}
export interface MoneyConsumption {
  subtotal_usd: string; iva_usd: string; total_usd: string; billable_quantity: number; free_quantity: number;
  unpriced_count: number; categories: CategoryConsumption[];
}
export interface BranchConsumption {
  codes: string[]; label: string; status: string; consumption: MoneyConsumption | null;
}
export interface ProviderConsumption {
  complete: boolean; status: string; data_as_of: string; period: { includesToday: boolean };
  reported_consumption: MoneyConsumption; branches: BranchConsumption[];
}
export interface CostScenario {
  estimated_received: number; unestimated_received: number;
  low_usd: string | null; high_usd: string | null; is_billed: boolean;
}
export interface CohortTotals {
  cost_scenario?: CostScenario;
  observed_cost_scenario?: CostScenario;
  category_disagreement_received?: number;
  lots: number; lots_with_stats: number; recipients: number; sent_pending: number; delivered: number;
  viewed: number; failed: number; received: number; without_status: number;
  recipients_without_stats: number; count_conflict_lots: number; complete: boolean;
}
export interface CohortRow extends CohortTotals { key: string; }
export interface FixReference {
  source: 'Banxico'; series: 'SF43718'; method: 'FIX_PERIOD_MEAN' | 'FIX_LAST_AVAILABLE';
  rate: string; quote_count: number; first_quote: string; last_quote: string;
  from: string; to: string; observed_at: string;
}
export interface MonthlyConsumption {
  fx?: FixReference | null;
  from: string; to: string; data_as_of: string; complete: boolean; closed: boolean; includes_today: boolean;
  total_usd: string; subtotal_usd: string; iva_usd: string; billable_quantity: number; free_quantity: number;
}
export interface ConsumptionHistory {
  monthly: MonthlyConsumption[]; previous: MonthlyConsumption | null;
  previous_period: { from: string; to: string } | null; comparable: boolean; selected: MonthlyConsumption | null;
}
export interface ConsumptionReport {
  fx?: FixReference | null;
  history?: ConsumptionHistory;
  provider: ProviderConsumption | null;
  suite: { inventory?: { observed_at: string; branch_count: number; template_pairs: number } | null; totals: CohortTotals; stats_as_of: string | null; dimensions: Record<string, CohortRow[]> };
  comparison: { provider_billable_templates: number; suite_received: number; difference: number | null; is_attribution: boolean } | null;
}

@Injectable({ providedIn: 'root' })
export class MarketingIVentasConsumptionService {
  constructor(private readonly http: HttpClient) {}
  getReport(from: string, to: string) {
    const params = new HttpParams().set('from', from).set('to', to).set('history', '1');
    return this.http.get<ConsumptionReport>(environment.apiUrl + '/marketing/iventas-consumption', { params });
  }
}
