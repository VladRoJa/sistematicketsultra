import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { AutomationObservationDialogComponent, AutomationObservationDialogData } from './automation-observation-dialog.component';
import { AutomationErrorDetailDialogComponent, AutomationErrorDialogData } from './automation-error-detail-dialog.component';
import { catchError, forkJoin, from, map, mergeMap, of, Subject, takeUntil } from 'rxjs';
import { AutomationControlService } from './automation-control.service';
import { DataFreshnessService, DatasetFreshness, FreshnessDatasetKey } from '../shared/data-freshness-indicator/data-freshness.service';
import { DataFreshnessIndicatorComponent } from '../shared/data-freshness-indicator/data-freshness-indicator.component';
import { classifyObservationRuns, hasRunFailure, isHistoricalRunFailure, classifyReferenceHour, currentTijuanaClock, ObservationState, ReferenceState } from './automation-control-timeline-display';
import { Job, Run, Summary, Dataset, TimelineWorker, TimelineJob, TimelineObservation, WorkerHealth, WorkerLiveness, EffectiveJobSchedule, GascaSmsQueueTelemetry, GascaSmsPulseTelemetry, GascaSmsPulseState, SchedulerAlertSummary } from './automation-control.models';

@Component({ selector:'app-automation-control',standalone:true,imports:[CommonModule,FormsModule,MatDialogModule,MatIconModule,DataFreshnessIndicatorComponent],
  templateUrl:'./automation-control.component.html',styleUrls:['./automation-control.component.css'] })
export class AutomationControlComponent implements OnInit,OnDestroy {
  readonly pageSize=20;
  readonly hours=Array.from({length:24},(_,i)=>String(i).padStart(2,'0')+':00');
  tijuanaClock=currentTijuanaClock(new Date());
  timelineDate=new Date().toLocaleDateString('en-CA',{timeZone:'America/Tijuana'});
  timelineWorkers:TimelineWorker[]=[];
  workerHealth:WorkerHealth[]=[];
  smsQueue:GascaSmsQueueTelemetry|null=null;
  smsQueueUnavailable=false;
  smsPulse:GascaSmsPulseTelemetry|null=null;
  smsPulseUnavailable=false;
  alertSummary:SchedulerAlertSummary|null=null;
  effectiveSchedules:EffectiveJobSchedule[]=[];
  configUnavailable=false;
  healthUnavailable=false;
  healthCheckedAt:string|null=null;
  loadingTimeline=false;
  timelineError='';
  selectedObservation:TimelineObservation|null=null;
  selectedObservationJob='';

  private readonly destroyed$=new Subject<void>();
  private sequence=0;
  private latestRunSequence=0;
  latestRuns:Record<string,Run|null>={};
  latestRunUnavailable:Record<string,boolean>={};
  summary:Summary|null=null; jobs:Job[]=[]; datasets:Dataset[]=[];
  datasetEvidence:Record<string,DatasetFreshness|null>={};
  selected:Job|null=null; runs:Run[]=[]; coverage='UNKNOWN'; offset=0; hasMore=false;
  domain=''; search=''; loading=true; loadingRuns=false; error=''; runsError='';
  constructor(private readonly api:AutomationControlService,
    private readonly freshnessApi:DataFreshnessService, private readonly dialog:MatDialog){}
  ngOnInit():void { this.refresh(); }
  ngOnDestroy():void { this.destroyed$.next();this.destroyed$.complete(); }
  get domains():string[] {return [...new Set(this.jobs.map(j=>j.domain))].sort();}
  get visibleJobs():Job[] {
    const text=this.search.trim().toLowerCase();
    return this.jobs.filter(j=>(!this.domain||j.domain===this.domain)&&
      (!text||[j.label,j.key,j.worker_key].some(v=>v.toLowerCase().includes(text))));
  }
  get page():number {return Math.floor(this.offset/this.pageSize)+1;}
  isFreshnessDataset(key:string):boolean {
    return key==='marketing.sales_funnel'||key==='track.daily';
  }
  freshnessModuleKey(key:string):FreshnessDatasetKey {
    // Template guards unknown future datasets; no implicit third SLA is assumed.
    return key==='track.daily' ? 'track.daily' : 'marketing.sales_funnel';
  }
  datasetEvidenceLabel(datasetKey:string):string {
    const state=this.datasetEvidence[datasetKey];
    if(!state)return 'Frescura no verificable';
    if(datasetKey==='track.daily'){
      if(state.status==='LATE')return 'Base nocturna atrasada';
      if(state.status==='LAGGING')return 'Base nocturna pendiente';
      if(state.status==='NOT_DUE')return 'Base nocturna: aún no vence';
    }
    if(state.latest_complete_business_date)
      return 'Corte conjunto: '+state.latest_complete_business_date;
    if(state.latest_catalog_matched_business_date)
      return 'Coincide con catálogo actual: '+state.latest_catalog_matched_business_date;
    if(state.latest_observed_business_date)
      return 'Evidencia: '+state.latest_observed_business_date;
    return 'Sin corte certificado';
  }
  datasetEvidenceDetail(datasetKey:string):string {
    const evidence=this.datasetEvidence[datasetKey];
    if(!evidence)return 'No se pudo consultar evidencia de cortes.';
    const coverage=evidence.track_coverage?.coverage;
    if(!coverage)return evidence.detail;
    const deadline=evidence.track_base_sla?.due_at;
    const slaText=deadline?' Límite base nocturna: '+deadline+'.':'';
    return evidence.detail+slaText+' Filas Track: '+coverage.actual_branch_count+
      '/'+coverage.expected_branch_count+' sucursales; faltantes: '+
      coverage.missing_branch_codes.length+', sobrantes: '+
      coverage.unexpected_branch_codes.length+'.';
  }
  effectiveJob(jobKey:string):EffectiveJobSchedule|undefined {
    return this.effectiveSchedules.find(j=>j.job_key===jobKey);
  }
  effectiveLabel(jobKey:string):string {
    const entry=this.effectiveJob(jobKey);
    if(!entry||entry.state==='UNVERIFIED'||!entry.schedule)return 'Sin verificar';
    if(entry.state==='DISABLED')return 'Deshabilitado';
    const schedule=entry.schedule;
    if(schedule.kind==='RETENTION_AUTO_SEND')return 'SEND automatico: dias 1 y 16, '+schedule.slots[0];
    if(schedule.kind==='RETENTION_PREVIEW')return 'Sin SEND automatico: '+schedule.slots[0];
    if(schedule.kind==='HOURLY_WINDOW'&&schedule.slots.length>1){
      return schedule.slots[0]+'–'+schedule.slots[schedule.slots.length-1]+' (horario local)';
    }
    if(schedule.slots.length) return schedule.slots.join(', ');
    if(schedule.interval_seconds){
      const n=schedule.interval_seconds;
      return n%60===0?'Cada '+(n/60)+' min':'Cada '+n+' s';
    }
    const names:Record<string,string>={
      CONDITIONAL:'Según condiciones',PENDING_REQUEST:'Cuando hay solicitud',
      NIGHTLY_WINDOW:'Ventana nocturna condicionada',
      INTERVAL_CHECK:'Comprobación periódica',
    };
    return names[schedule.kind]||'Condicional';
  }
  retentionNextNominal():string {
    const entry=this.effectiveJob('reports.retention_iventas');
    if(entry?.state!=='REPORTED'||entry.schedule?.kind!=='RETENTION_AUTO_SEND'||!entry.schedule.slots.length)return '';
    const clock=currentTijuanaClock(new Date());
    const slot=entry.schedule.slots[0];
    const [year,month,day]=clock.date.split('-').map(Number);
    // Calendar arithmetic uses UTC only to build date labels, not worker timestamps.
    const next=day<16?new Date(Date.UTC(year,month-1,16)):new Date(Date.UTC(year,month,1));
    if((day===1||day===16)&&clock.time<slot){
      return clock.date+' '+slot;
    }
    return next.toISOString().slice(0,10)+' '+slot;
  }
  isRetention(job:Job|null):boolean {return job?.key==='reports.retention_iventas';}
  retentionRunLabel(run:Run):string {
    const c=run.counts;
    if(run.evidence_type==='RETENTION_PREVIEW_ONLY')return 'PREVIEW: '+(c?.capacity_reviewed_recipients??0)+' prevalidados; sin envios';
    if(run.evidence_type==='RETENTION_BLOCKED_ATTEMPT')return 'Bloqueado: '+(run.retention?.reason_code??'Revisar');
    const base=(c?.groups_submitted??0)+'/'+(c?.groups_expected??0)+' grupos aceptados; '+(c?.recipients_submitted??0)+' socios';
    if(run.status_raw!=='PARTIAL')return base;
    const detail=[
      c?.groups_review?(c.groups_review+' grupos por revisar'):'',
      c?.groups_not_sent?(c.groups_not_sent+' grupos no enviados'):'',
      c?.branches_omitted?(c.branches_omitted+' sucursales omitidas'):'',
      c?.recipients_held?(c.recipients_held+' socios retenidos'):'',
    ].filter(Boolean).join(' · ');
    return base+' · '+(detail||'Parcial');
  }
  effectiveDetail(jobKey:string):string {
    const entry=this.effectiveJob(jobKey);
    if(!entry||!entry.schedule||entry.state==='UNVERIFIED') {
      return 'El worker no ha confirmado una programación vigente.';
    }
    const part='Configuración reportada por el worker en '+entry.schedule.timezone+'.';
    return part+(entry.schedule.conditional?
      ' Su ejecución depende de prioridades, reintentos o disponibilidad; no es una garantía.':
      ' Horario nominal, no confirma que la ejecución vaya a terminar correctamente.');
  }
  get healthyWorkers():number {
    return this.workerHealth.filter(worker=>worker.status==='HEALTHY').length;
  }
  workerState(workerKey:string):WorkerHealth|undefined {
    return this.workerHealth.find(worker=>worker.worker_key===workerKey);
  }
  get smsPulseState():GascaSmsPulseState {
    return this.smsPulse?.state??'UNKNOWN';
  }
  get smsPulseLabel():string {
    const names:Record<GascaSmsPulseState,string>={
      HEALTHY:'Envío confirmado',FAILED:'Fallo de envío',
      LATE:'Pulso atrasado',RUNNING:'En proceso',UNKNOWN:'Sin comprobar',
    };
    return names[this.smsPulseState];
  }
  get smsPulseClass():string {
    return 'sms-pulse-'+this.smsPulseState.toLowerCase();
  }
  get smsPulseDescription():string {
    const state=this.smsPulseState;
    if(this.smsPulseUnavailable)return 'No fue posible consultar el estado del pulso.';
    if(state==='FAILED')return 'Último pulso falló o quedó interrumpido. Revisa Google Messages.';
    if(state==='LATE')return 'Han pasado más de 2 h y 15 min sin un pulso confirmado.';
    if(state==='RUNNING')return 'Envío de control iniciado; pendiente de confirmación.';
    if(state==='HEALTHY')return 'Google Messages mostró el SMS de control como enviado.';
    return 'Aún no existe un pulso registrado o el monitoreo sigue desactivado.';
  }
  get smsSessionNeedsPairing():boolean {
    return this.smsQueue?.session_status==='REQUIRES_PAIRING';
  }
  get smsSessionLabel():string {
    return this.smsSessionNeedsPairing ? 'Requiere vinculación' : 'Sin comprobar';
  }
  workerHealthLabel(workerKey:string):string {
    const status=this.workerState(workerKey)?.status??'UNKNOWN';
    const names:Record<WorkerLiveness,string>={
      HEALTHY:'Latido vigente',DEGRADED:'Revisar',UNREACHABLE:'Sin latido',
      DISABLED:'Deshabilitado',UNKNOWN:'Desconocido',
    };
    return names[status];
  }
  workerHealthIcon(workerKey:string):string {
    const status=this.workerState(workerKey)?.status??'UNKNOWN';
    const icons:Record<WorkerLiveness,string>={
      HEALTHY:'favorite',DEGRADED:'warning_amber',UNREACHABLE:'heart_broken',
      DISABLED:'pause_circle',UNKNOWN:'help_outline',
    };
    return icons[status];
  }
  workerHealthClass(workerKey:string):string {
    return 'health-'+(this.workerState(workerKey)?.status??'UNKNOWN').toLowerCase();
  }
  workerHealthDetail(workerKey:string):string {
    const worker=this.workerState(workerKey);
    if(!worker||!worker.last_seen_at_utc) return 'Sin evidencia de latido persistido';
    const reason:Record<string,string>={
      RECENT_HEARTBEAT:'Último latido dentro de la tolerancia',
      MULTIPLE_ACTIVE_INSTANCES:'Varias instancias activas; revisar duplicidad',
      WORKER_DISABLED:'Worker deshabilitado',
      HEARTBEAT_LATE:'Último latido fuera de la tolerancia',
      HEARTBEAT_EXPIRED:'Sin latidos recientes; estado del proceso no confirmado',
      CLOCK_SKEW:'Hora del worker fuera de sincronía',
    };
    return (reason[worker.reason_code]??'Estado sin verificar')+
      ' · Último latido: '+this.formatDate(worker.last_seen_at_utc);
  }
  refresh():void {
    this.loadTimeline();
    this.sequence++;this.latestRunSequence++;this.loading=true;this.error='';
    forkJoin({summary:this.api.summary(),jobs:this.api.jobs(),datasets:this.api.datasets(),
      alerts:this.api.alertSummary().pipe(catchError(() => of(null))),
      health:this.api.workerHealth().pipe(catchError(() => of(null))),
      sms:this.api.smsQueue().pipe(catchError(() => of(null))),
      pulse:this.api.smsPulse().pipe(catchError(() => of(null))),
      schedules:this.api.effectiveSchedules().pipe(catchError(() => of(null))),
      funnel:this.freshnessApi.get('marketing.sales_funnel','GLOBAL').pipe(catchError(() => of(null))),
      track:this.freshnessApi.get('track.daily','GLOBAL').pipe(catchError(() => of(null)))})
      .pipe(takeUntil(this.destroyed$)).subscribe({
        next:({summary,jobs,datasets,health,schedules,funnel,track,sms,pulse,alerts})=>{
          this.summary=summary;this.jobs=jobs.jobs;this.datasets=datasets.datasets;this.loading=false;
          this.alertSummary=alerts;
          this.smsQueue=sms;this.smsQueueUnavailable=!sms;
          this.smsPulse=pulse;this.smsPulseUnavailable=!pulse;
          this.loadLatestRuns(this.jobs);
          this.configUnavailable=!schedules;
          this.effectiveSchedules=schedules?.jobs??[];
          this.datasetEvidence={'marketing.sales_funnel':funnel,'track.daily':track};
          this.healthUnavailable=!health;this.healthCheckedAt=health?.checked_at_utc??null;
          this.workerHealth=health?.workers??[...new Set(jobs.jobs.map(j=>j.worker_key))].sort()
            .map(worker_key=>({worker_key,status:'UNKNOWN' as const,
              reason_code:'HEALTH_API_UNAVAILABLE',last_seen_at_utc:null,instance_count:0}));
          const selected=this.jobs.find(j=>j.key===this.selected?.key);
          if(selected){this.select(selected);} else{this.close();}
        },
        error:()=>{this.loading=false;this.summary=null;this.jobs=[];this.datasets=[];this.smsQueue=null;this.smsPulse=null;this.alertSummary=null;this.close();
          this.error='No se pudo cargar Control de Automatizaciones.';}
      });
  }
  loadTimeline():void {
    this.tijuanaClock=currentTijuanaClock(new Date());
    if (!this.timelineDate) {return;}
    this.loadingTimeline=true;this.timelineError='';this.timelineWorkers=[];
    this.api.timeline(this.timelineDate).pipe(takeUntil(this.destroyed$)).subscribe({
      next:r=>{this.timelineWorkers=r.workers;this.loadingTimeline=false;},
      error:()=>{this.loadingTimeline=false;this.timelineError='No se pudo consultar la matriz diaria.';}
    });
  }
  timelineRuns(job:TimelineJob,hour:string):TimelineObservation[] {
    return job.observed[hour] || [];
  }
  timelineState(job:TimelineJob,hour:string):ObservationState {
    const runs=this.timelineRuns(job,hour);
    if(job.job_key==='gasca.sms_dispatch'&&runs.length){
      const state=runs[0].status_raw.toLowerCase();
      if(state==='sent')return 'completed';
      if(state==='failed')return 'error';
      if(['gasca_searching','ready_to_send','sms_sending'].includes(state))return 'running';
    }
    return classifyObservationRuns(runs);
  }
  timelineIcon(job:TimelineJob,hour:string):string {
    const icons:Record<ObservationState,string>={
      completed:'check_circle',replaced:'history',running:'sync',
      partial:'warning_amber',error:'cancel',unknown:'help_outline',
    };
    return icons[this.timelineState(job,hour)];
  }
  timelineObservationTitle(job:TimelineJob,hour:string):string {
    const runs=this.timelineRuns(job,hour);
    const label:Record<ObservationState,string>={
      completed:'Ejecución finalizada. Frescura de datos no verificada',
      replaced:'Versión sustituida, no es fallo',
      running:'Estado RUNNING registrado; actividad actual no verificada',
      partial:'Resultado parcial registrado',
      error:'Fallo registrado',
      unknown:'Estado de ejecución no reconocido',
    };
    return label[this.timelineState(job,hour)]+' · último resultado: '
      +(runs[0]?.status_raw||'desconocido')
      +' · '+runs.length+' ejecución(es) observada(s).';
  }
  referenceIcon(job:TimelineJob,hour:string):string {
    const state=this.referenceState(job,hour);
    return state==='FUTURE_REFERENCE'?'schedule'
      :state==='PAST_REFERENCE_UNVERIFIED'?'help_outline':'';
  }
  showObservation(job:TimelineJob,hour:string):void {
    const runs=this.timelineRuns(job,hour);
    if(!runs.length)return;
    const data: AutomationObservationDialogData = {jobLabel:job.label,jobKey:job.job_key,observation:runs[0]};
    this.dialog.open(AutomationObservationDialogComponent, {data, width:'min(560px, 96vw)', maxWidth:'96vw', autoFocus:false});
  }
  closeObservation():void {this.selectedObservation=null;this.selectedObservationJob='';}
  referenceState(job:TimelineJob,hour:string):ReferenceState {
    return classifyReferenceHour(this.timelineDate,hour,job.reference_slots,this.tijuanaClock);
  }
  referenceTitle(job:TimelineJob,hour:string):string {
    const state=this.referenceState(job,hour);
    if(state==='FUTURE_REFERENCE')return 'Horario de referencia futuro. Todavía no corresponde evaluarlo.';
    if(state==='PAST_REFERENCE_UNVERIFIED')return 'Horario de referencia pasado sin ejecución atribuible. No confirma fallo ni atraso.';
    return 'Sin ejecución observada en esta hora.';
  }
  openLastError(job:Job):void {
    const data:AutomationErrorDialogData={jobKey:job.key,jobLabel:job.label};
    this.dialog.open(AutomationErrorDetailDialogComponent,{
      data,width:'min(610px,96vw)',maxWidth:'96vw',autoFocus:false,
    });
  }
  openRunDiagnostic(run:Run):void {
    if(!this.selected)return;
    const data:AutomationErrorDialogData={
      jobKey:this.selected.key,jobLabel:this.selected.label,runId:run.run_id,
    };
    this.dialog.open(AutomationErrorDetailDialogComponent,{
      data,width:'min(610px,96vw)',maxWidth:'96vw',autoFocus:false,
    });
  }
  canDiagnose(run:Run):boolean {
    return ['FAILED','ERROR','TIMED_OUT','PARTIAL'].includes(run.status_raw.toUpperCase());
  }
  select(job:Job):void {this.selected=job;this.offset=0;this.loadRuns();}
  close():void {this.sequence++;this.selected=null;this.runs=[];this.runsError='';this.loadingRuns=false;}
  pageBy(step:-1|1):void {
    if(this.loadingRuns||(step<0&&this.offset===0)||(step>0&&!this.hasMore))return;
    this.offset=Math.max(0,this.offset+step*this.pageSize);this.loadRuns();
  }
  loadRuns():void {
    if(!this.selected)return;
    const seq=++this.sequence;this.loadingRuns=true;this.runsError='';this.runs=[];this.hasMore=false;
    this.api.runs(this.selected.key,this.offset,this.pageSize).pipe(takeUntil(this.destroyed$)).subscribe({
      next:r=>{if(seq!==this.sequence)return;this.runs=r.rows;this.coverage=r.coverage;
        this.hasMore=r.has_more;this.loadingRuns=false;},
      error:()=>{if(seq!==this.sequence)return;this.loadingRuns=false;this.runsError='No se pudo cargar el historial.';}
    });
  }
  /** Solo el último intento atribuido a cada job; NO es un SLA de datos. */
  private loadLatestRuns(jobs:Job[]):void {
    const sequence=++this.latestRunSequence;
    this.latestRuns={};
    this.latestRunUnavailable={};
    const instrumented=jobs.filter(job=>job.run_history_coverage!=='NOT_INSTRUMENTED');
    from(instrumented).pipe(
      mergeMap(job=>this.api.runs(job.key,0,1).pipe(
        map(response=>({key:job.key,run:response.rows[0]??null,unavailable:false})),
        catchError(()=>of({key:job.key,run:null,unavailable:true})),
      ),4),
      takeUntil(this.destroyed$),
    ).subscribe(({key,run,unavailable})=>{
      if(sequence!==this.latestRunSequence)return;
      this.latestRuns[key]=run;
      if(unavailable)this.latestRunUnavailable[key]=true;
    });
  }
  latestRun(job:Job):Run|null {
    return this.latestRuns[job.key]??null;
  }
  latestRunTime(job:Job):string {
    const run=this.latestRun(job);
    return run
      ? this.formatDate(run.finished_at_utc||run.observed_at_utc||run.started_at_utc)
      : '—';
  }
  latestRunState(job:Job):ObservationState {
    const run=this.latestRun(job);
    if(this.latestRunIsHistorical(job))return 'replaced';
    if(job.key==='gasca.sms_dispatch'&&run){
      const status=run.status_raw.toLowerCase();
      if(status==='sent')return 'completed';
      if(status==='failed')return 'error';
      if(['gasca_searching','ready_to_send','sms_sending'].includes(status))return 'running';
    }
    return run?classifyObservationRuns([run]):'unknown';
  }
  latestRunStatus(job:Job):string {
    if(job.run_history_coverage==='NOT_INSTRUMENTED')return 'Sin instrumentación';
    if(!(job.key in this.latestRuns))return 'Consultando…';
    if(this.latestRunUnavailable[job.key])return 'No verificable';
    const run=this.latestRun(job);
    if(!run)return 'Sin registro';
    if(job.key==='gasca.sms_dispatch'){
      const status=run.status_raw.toLowerCase();
      if(status==='sent')return 'SMS enviado';
      if(status==='pending')return 'En cola';
      if(['gasca_searching','ready_to_send','sms_sending'].includes(status))return 'Procesando';
      if(status==='failed')return 'Última solicitud fallida';
      return 'No enviado (regla Gasca)';
    }
    // El audit de reportes solo acredita finalizaciones, no captura fallos.
    if(job.run_history_coverage==='COMPLETION_MARKERS_ONLY')return 'Finalización observada';
    const historical=this.latestRunIsHistorical(job)?'Histórico · ':'';
    if(this.isRetention(job))return historical+this.retentionRunLabel(run);
    if(job.key==='reports.churn_mensual_iventas'){
      if(run.evidence_type==='CHURN_PREVIEW_ONLY')return historical+'Simulación · sin envíos';
      const counts=run.counts;
      const recovered=counts?.cohorts_recovered??0;
      const review=(counts?.cohorts_review??0)+(counts?.cohorts_blocked??0)+(counts?.cohorts_not_sent??0);
      const pending=counts?.cohorts_pending??0;
      const suffix=[
        recovered?recovered+' grupos recuperados':'',
        counts?.recipients_recovery_excluded?counts.recipients_recovery_excluded+' excluidos al revalidar':'',
        counts?.recipients_omitted_authorized?counts.recipients_omitted_authorized+' omitidos por decisión autorizada':'',
        review?review+' grupos por revisar':'',
        pending?pending+' pendientes':'',
        counts?.excluded_branch_recipients?counts.excluded_branch_recipients+' excluidos por cobertura':'',
      ].filter(Boolean).map(detail=>' · '+detail).join('');
      const prefix=historical+(run.status_raw==='COMPLETED'&&recovered?'Recuperado · ':run.status_raw==='PARTIAL'?'Parcial · ':'');
      return prefix+(counts?.recipients_submitted??0)+' aceptados · '+(counts?.members_paid_active_after_acceptance??0)+' activos observados'+suffix;
    }
    if(job.key==='reports.cobranza_iventas_multibranch'){
      const counts=run.counts;
      const accepted=counts?.branches_submitted??0;
      const total=counts?.branches_expected??counts?.branches_observed??0;
      if(this.latestRunState(job)==='completed')return accepted+'/'+total+' aceptadas';
      if(this.latestRunState(job)==='running')return 'En proceso · '+accepted+'/'+total;
      return historical+'Revisar · '+accepted+'/'+total;
    }
    if (job.key === 'reports.iventas_activity' && run.status_raw === 'COMPLETED') {
      return run.evidence_type === 'IVENTAS_EMAIL_SENT' ? 'Aceptado por SMTP' : 'Reporte generado';
    }
    const labels:Record<ObservationState,string>={
      completed:'OK',replaced:'Sustituida',running:'Ejecutando',
      partial:'Parcial',error:'FALLÓ',unknown:'No verificable',
    };
    return historical?historical+run.status_raw:labels[this.latestRunState(job)];
  }
  isCobranzaMultibranch(job:Job|null):boolean {
    return job?.key==='reports.cobranza_iventas_multibranch';
  }
  cobranzaBranchStatus(status:string):string {
    const labels:Record<string,string>={
      SUBMITTED:'Aceptada por iVentas',
      PENDING:'Pendiente/en proceso',
      SKIPPED:'Omitida',
      REVIEW_REQUIRED:'Requiere revisión',
    };
    return labels[status]??'No verificable';
  }
  private latestRunHasFailure(job:Job):boolean {
    const run=this.latestRun(job);
    return job.run_history_coverage==='DOMAIN_RUNS' &&
      !!run && hasRunFailure(run.status_raw);
  }
  latestRunIsHistorical(job:Job):boolean {
    const run=this.latestRun(job);
    return this.latestRunHasFailure(job)&&!!run&&isHistoricalRunFailure(job.key,run,this.alertSummary);
  }
  latestRunIsFailure(job:Job):boolean {
    return this.latestRunHasFailure(job)&&!this.latestRunIsHistorical(job);
  }
  openLatestFailure(job:Job):void {
    const run=this.latestRun(job);
    if(!run||!this.latestRunIsFailure(job))return;
    this.dialog.open(AutomationErrorDetailDialogComponent,{
      data:{jobKey:job.key,jobLabel:job.label,runId:run.run_id},
      width:'min(610px,96vw)',maxWidth:'96vw',autoFocus:false,
    });
  }
  formatDate(value:string|null):string {
    if(!value)return 'Sin registro';
    const date=new Date(value);
    return isNaN(date.getTime())?'Fecha no disponible':date.toLocaleString('es-MX',{timeZone:'America/Tijuana'});
  }
}
