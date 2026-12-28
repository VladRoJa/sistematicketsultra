export interface Job { key:string; label:string; domain:string; worker_key:string; schedule_reference:string; priority_policy:string; run_history_coverage:string; worker_health:string; manual_run_supported:boolean; }
export interface CobranzaBranchObservation {
  branch:string; status:'SUBMITTED'|'PENDING'|'SKIPPED'|'REVIEW_REQUIRED';
  job_status:string|null; provider_status:string|null;
  recipients:number; reason_code:string|null; identity_excluded_count?:number;
}
export interface RetentionRunDetail {
  mode:string|null; cutoff_date:string|null;
  maximum_estimated_usd:string|null; budget_limit_usd:string|null; reason_code:string|null;
  branches:{branch:string;branch_id:number;stage?:number;status:string;recipients:number;reason_code:string|null;job_status:string|null}[];
}
export interface Run {
  run_id:number; business_date:string|null;
  started_at_utc:string|null; finished_at_utc:string|null;
  status_raw:string; is_canonical:boolean|null; is_current:boolean|null;
  version_type?:string; evidence_type?:string; observed_at_utc?:string|null;
  error_available:boolean; counts?:{
    branches_expected?:number|null; branches_observed?:number;
    branches_submitted?:number; branches_pending?:number;
    branches_skipped?:number; branches_review?:number;
    branches_missing?:number; recipients_submitted?:number;
    members_paid_active_after_acceptance?:number;
    cohorts_omitted_authorized?:number; recipients_omitted_authorized?:number;
    cohorts_recovered?:number; recipients_recovered?:number; recipients_recovery_excluded?:number;
    excluded_branch_recipients?:number;
    cohorts_review?:number; cohorts_blocked?:number; cohorts_not_sent?:number; cohorts_pending?:number;
    groups_expected?:number; groups_submitted?:number; groups_pending?:number;
    groups_review?:number; groups_not_sent?:number; recipients_prepared?:number;
    potential_recipients?:number; recipients_held?:number; recipients_omitted?:number;
    branches_omitted?:number; followups_completed?:number; capacity_reviewed_recipients?:number;
    candidate_count?:number;
  };
  branches?:CobranzaBranchObservation[];
  retention?:RetentionRunDetail;
}
export interface RunsResponse { rows:Run[]; coverage:string; has_more:boolean; limit:number; offset:number; }
export interface Summary { worker_count:number; job_count:number; dataset_count:number; worker_health:string; manual_actions_enabled:boolean; }
export interface Dataset { key:string; label:string; data_freshness:string; latest_complete_business_date:string|null; sources:unknown[]; }

export interface TimelineObservation extends Run { observed_hour:string; observed_time:string; }
export interface TimelineJob {
  job_key:string;label:string;schedule_kind:string;reference_slots:string[];
  schedule_verified:boolean;coverage:string;observed:Record<string,TimelineObservation[]>;
}
export interface TimelineWorker { worker_key:string;jobs:TimelineJob[]; }
export interface TimelineResponse { date:string;timezone:string;schedule_verified:boolean;workers:TimelineWorker[]; }

export interface AutomationDiagnostic {
  job_key:string; run_id:number|null; business_date:string|null;
  status?:string; started_at_utc?:string|null; finished_at_utc?:string|null;
  diagnostic_state:string; error_code?:string|null; sanitized_message:string;
  failed_stage?:string|null; correlation_id?:string|null;
  log_lines:string[]; truncated:boolean; source?:string; failure_recency?:string;
  log_state?:string; counts?:{
    branches_requested:number;branches_completed:number;branches_failed:number;
    aliases_unresolved:number;
  };
  branch_failures?:{branch_code:string;error_type:string}[];
  failure_details_coverage?:string;
  failure_details_truncated?:boolean;
}

export type WorkerLiveness = 'HEALTHY'|'DEGRADED'|'UNREACHABLE'|'DISABLED'|'UNKNOWN';
export interface WorkerHealth {
  worker_key:string; status:WorkerLiveness; reason_code:string;
  last_seen_at_utc:string|null; instance_count:number;
}
export interface WorkerHealthResponse {
  checked_at_utc:string; workers:WorkerHealth[]; coverage:string;
}

export type EffectiveScheduleState = 'REPORTED'|'DISABLED'|'UNVERIFIED';
export interface EffectiveScheduleSpec {
  enabled:boolean; timezone:string; kind:string; slots:string[];
  conditional:boolean; interval_seconds:number|null;
}
export interface EffectiveJobSchedule {
  job_key:string; worker_key:string; state:EffectiveScheduleState;
  reason_code:string; schedule:EffectiveScheduleSpec|null;
  source:string|null; next_due_at:null;
}
export interface EffectiveSchedulesResponse {
  checked_at_utc:string; jobs:EffectiveJobSchedule[];
}

/** Observable evidence only: not a live Google Messages authentication check. */
export interface GascaSmsQueueTelemetry {
  checked_at_utc:string;
  coverage:'REQUEST_STATUSES';
  session_status:'UNVERIFIED'|'REQUIRES_PAIRING';
  session_reason:string;
  pending:number;
  in_progress:number;
  sent_last_24h:number;
  failed_last_24h:number;
  last_sent_at_utc:string|null;
  last_failed_at_utc:string|null;
}

/** Sender-confirmed SMS probe. Not carrier delivery or worker liveness. */
export type GascaSmsPulseState = 'HEALTHY'|'FAILED'|'LATE'|'RUNNING'|'UNKNOWN';
export interface GascaSmsPulseTelemetry {
  checked_at_utc:string; coverage:'PERSISTED_SMS_PULSE';
  state:GascaSmsPulseState; interval_seconds:number;
  last_attempt_at_utc:string|null; last_success_at_utc:string|null;
  last_error_code:string|null; consecutive_failures:number;
  delivery_verified:false;
}

/** Observed automation incidents; unknown coverage is never an invented failure. */
export type SchedulerAlertState = 'CLEAR'|'WARNING'|'CRITICAL';
export interface SchedulerAlertIssue {
  key:string; kind:'WORKER'|'SMS_PULSE'|'JOB_RUN';
  label:string; severity:'WARNING'|'CRITICAL';
  reason_code:string; observed_at_utc:string|null;
}
export interface SchedulerAlertSummary {
  checked_at_utc:string; state:SchedulerAlertState;
  issue_count:number; critical_count:number; warning_count:number;
  issues:SchedulerAlertIssue[]; coverage:string;
  checked_worker_count:number; checked_run_job_count:number;
  limitations:string;
}
