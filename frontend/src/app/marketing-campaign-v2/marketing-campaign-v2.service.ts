import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from 'src/environments/environment';

import {
  CampaignV2TemplateProbeMatrix,
  IventasTemplateUpload,
  IventasTemplateUploadsResponse,
  CampaignV2ExcelPreview,
  CampaignV2ExcelFrozen,
  CampaignV2AudienceDefinitionRequest,
  CampaignV2BlacklistImportResult,
  CampaignV2BlacklistSummary,
  CampaignV2CampaignDetail,
  CampaignV2CommercialAttribution,
  CampaignV2CommercialAttributionBatchResponse,
  CampaignV2CampaignPage,
  CampaignV2CampaignQuery,
  CampaignV2ConsolidatedReport,
  CampaignV2PerformanceReport,
  CampaignV2DispatchTemplatesResponse,
  CampaignV2BudgetRateRevision,
  CampaignV2ChannelPortfolioEvidence,
  CampaignV2ChannelPortfolioEvidenceRequest,
  CampaignV2QaManualBaseRequest,
  CampaignV2QaManualPreview,
  CampaignV2QaManualFreezeRequest,
  CampaignV2QaManualFrozen,
  CampaignV2PortfolioReviewResponse,
  CampaignV2ChannelPortfolioEvidenceResponse,
  CampaignV2PortfolioReference,
  CampaignV2PortfolioReferenceRequest,
  CampaignV2PortfolioReferencesResponse,
  CampaignV2QuotaEvidence,
  CampaignV2QuotaPolicyRevision,
  CampaignV2QuotaAttestation,
  CampaignV2QuotaPolicyRequest,
  CampaignV2QuotaAttestationRequest,
  CampaignV2BranchReview,
  CampaignV2PreviousContactReview,
  CampaignV2PreparationApplyResponse,
  CampaignV2PreparationApplyRequest,
  CampaignV2BudgetRateRequest,
  CampaignV2BudgetRatesResponse,
  CampaignV2DispatchTemplate,
  CampaignV2ChannelBinding,
  CampaignV2ChannelBindingRequest,
  CampaignV2ChannelBindingsResponse,
  CampaignV2CatalogBranchesResponse,
  CampaignV2TemplateConfigRequest,
  CampaignV2FreezeRequest,
  CampaignV2FreezeResponse,
  CampaignV2IndividualReport,
  CampaignV2OptionsResponse,
  CampaignV2CommercialTariff,
  CampaignV2GovernedApprovalState,
  CampaignV2GovernedApprovalRequest,
  CampaignV2GovernedApprovalCreated,
  CampaignV2GovernedMaterialize,
  CampaignV2GovernedExecutionReview,
  CampaignV2GovernedExecutionReviewReady,
  CampaignV2GovernedAuthorizeRequest,
  CampaignV2GovernedAuthorizedResponse,
  CampaignV2GovernedExecuteRequest,
  CampaignV2GovernedExecuteResult,
  CampaignV2GovernedMonitor,
  CampaignV2PreflightResponse,
  CampaignV2TemplateEvidenceResult,
  CampaignV2PreviewDetailRequest,
  CampaignV2PreviewDetailResponse,
  CampaignV2PreviewResponse,
  CampaignV2Purpose,
  CampaignV2RecipientDetail,
  CampaignV2RecipientPage,
  CampaignV2RecipientProviderStatusCode,
  CampaignV2FollowupPreview,
  CampaignV2FollowupFrozen,
  CampaignV2FollowupStatus,
  CampaignV2ReportingFilters,
  CampaignV2SubmitResponse,
  CampaignV2SubmitState,
  CampaignV2FailedRecoveryPreview,
  CampaignV2FailedRecoveryFrozen,
  CampaignV2TariffClassificationRequest,
  CampaignV2TariffClassificationResult,
  CampaignV2UnclassifiedTariffsResponse,
} from './marketing-campaign-v2.models';
import { BackgroundDispatchJob, BackgroundDispatchJobsResponse, BackgroundDispatchStartRequest } from './background-dispatch.model';

@Injectable({
  providedIn: 'root',
})
export class MarketingCampaignV2Service {
  getTemplateProbes(campaignId: number, templateId: number): Observable<CampaignV2TemplateProbeMatrix> {
    return this.http.get<CampaignV2TemplateProbeMatrix>(
      `${this.apiUrl}/${campaignId}/dispatch/template-probes`,
      { params: new HttpParams().set('template_id', templateId) },
    );
  }

  prepareTemplateProbes(campaignId: number, request: {
    template_id: number; recipient_name: string; phone: string;
    authorization_reference: string; confirmed_authorized: boolean;
    selected_channel_ids: string[];
  }): Observable<CampaignV2TemplateProbeMatrix> {
    return this.http.post<CampaignV2TemplateProbeMatrix>(
      `${this.apiUrl}/${campaignId}/dispatch/template-probes`, request,
    );
  }
  getCatalogTemplateCertifications(templateId: number): Observable<CampaignV2TemplateProbeMatrix> {
    return this.http.get<CampaignV2TemplateProbeMatrix>(
      this.apiUrl + '/dispatch/template-certifications/' + templateId,
    );
  }

  prepareCatalogTemplateCertifications(templateId: number, request: {
    recipient_name: string; phone: string;
    authorization_reference: string; confirmed_authorized: boolean;
    selected_channel_ids: string[];
  }): Observable<CampaignV2TemplateProbeMatrix> {
    return this.http.post<CampaignV2TemplateProbeMatrix>(
      this.apiUrl + '/dispatch/template-certifications/' + templateId, request,
    );
  }

  private readonly apiUrl = `${environment.apiUrl}/marketing/campaigns-v2`;

  constructor(private readonly http: HttpClient) {}

  getOptions(): Observable<CampaignV2OptionsResponse> {
    return this.http.get<CampaignV2OptionsResponse>(`${this.apiUrl}/options`);
  }

  getCommercialTariffs(): Observable<{ tariffs: CampaignV2CommercialTariff[] }> {
    return this.http.get<{ tariffs: CampaignV2CommercialTariff[] }>(`${this.apiUrl}/commercial-tariffs`);
  }

  getBlacklistSummary(): Observable<CampaignV2BlacklistSummary> {
    return this.http.get<CampaignV2BlacklistSummary>(`${this.apiUrl}/blacklist`);
  }

  private excelForm(file: File, name: string, purpose: CampaignV2Purpose, templateId: number): FormData {
    const payload = new FormData();
    payload.append('file', file, file.name);
    payload.append('name', name);
    payload.append('purpose', purpose);
    payload.append('template_id', String(templateId));
    return payload;
  }

  previewExcel(file: File, name: string, purpose: CampaignV2Purpose, templateId: number): Observable<CampaignV2ExcelPreview> {
    return this.http.post<CampaignV2ExcelPreview>(
      `${this.apiUrl}/excel/preview`, this.excelForm(file, name, purpose, templateId),
    );
  }

  freezeExcel(file: File, name: string, purpose: CampaignV2Purpose, templateId: number, fingerprint: string): Observable<CampaignV2ExcelFrozen> {
    const payload = this.excelForm(file, name, purpose, templateId);
    payload.append('expected_preview_fingerprint', fingerprint);
    return this.http.post<CampaignV2ExcelFrozen>(`${this.apiUrl}/excel/freeze`, payload);
  }

  importBlacklist(file: File): Observable<CampaignV2BlacklistImportResult> {
    const formData = new FormData();
    formData.append('file', file, file.name);
    return this.http.post<CampaignV2BlacklistImportResult>(
      `${this.apiUrl}/blacklist/import`,
      formData,
    );
  }

  exportBlacklist(): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/blacklist/export`,
      { responseType: 'blob' },
    );
  }

  preview(request: CampaignV2AudienceDefinitionRequest): Observable<CampaignV2PreviewResponse> {
    return this.http.post<CampaignV2PreviewResponse>(`${this.apiUrl}/preview`, request);
  }

  previewDetail(
    request: CampaignV2PreviewDetailRequest,
  ): Observable<CampaignV2PreviewDetailResponse> {
    return this.http.post<CampaignV2PreviewDetailResponse>(
      `${this.apiUrl}/preview-detail`,
      request,
    );
  }

  freeze(request: CampaignV2FreezeRequest): Observable<CampaignV2FreezeResponse> {
    return this.http.post<CampaignV2FreezeResponse>(this.apiUrl, request);
  }

  listCampaigns(query: CampaignV2CampaignQuery): Observable<CampaignV2CampaignPage> {
    let params = new HttpParams()
      .set('page', String(query.page))
      .set('page_size', String(query.page_size));

    if (query.purpose) {
      params = params.set('purpose', query.purpose);
    }
    if (query.source) {
      params = params.set('source', query.source);
    }
    if (query.include_qa !== undefined) {
      params = params.set('include_qa', String(query.include_qa));
    }

    return this.http.get<CampaignV2CampaignPage>(this.apiUrl, { params });
  }

  getCampaign(campaignId: number): Observable<CampaignV2CampaignDetail> {
    return this.http.get<CampaignV2CampaignDetail>(`${this.apiUrl}/${campaignId}`);
  }

  getCommercialAttributionBatch(campaignIds: number[]): Observable<CampaignV2CommercialAttributionBatchResponse> {
    return this.http.post<CampaignV2CommercialAttributionBatchResponse>(
      `${this.apiUrl}/commercial-attribution/summary`,
      { campaign_ids: campaignIds },
    );
  }

  getCommercialAttribution(campaignId: number): Observable<CampaignV2CommercialAttribution> {
    return this.http.get<CampaignV2CommercialAttribution>(
      `${this.apiUrl}/${campaignId}/commercial-attribution`,
    );
  }

  listDispatchTemplates(
    purpose: CampaignV2Purpose,
  ): Observable<CampaignV2DispatchTemplatesResponse> {
    const params = new HttpParams().set('purpose', purpose);
    return this.http.get<CampaignV2DispatchTemplatesResponse>(
      `${this.apiUrl}/dispatch/templates`,
      { params },
    );
  }

  listDispatchTemplatesAdmin(): Observable<CampaignV2DispatchTemplatesResponse> {
    return this.http.get<CampaignV2DispatchTemplatesResponse>(
      `${this.apiUrl}/dispatch/templates/admin`,
    );
  }

  listDispatchChannelBindings(): Observable<CampaignV2ChannelBindingsResponse> {
    return this.http.get<CampaignV2ChannelBindingsResponse>(
      `${this.apiUrl}/dispatch/channel-bindings`,
    );
  }

  listDispatchCatalogBranches(): Observable<CampaignV2CatalogBranchesResponse> {
    return this.http.get<CampaignV2CatalogBranchesResponse>(
      `${this.apiUrl}/dispatch/catalog-branches`,
    );
  }

  listIventasTemplateUploads(): Observable<IventasTemplateUploadsResponse> {
    return this.http.get<IventasTemplateUploadsResponse>(`${this.apiUrl}/dispatch/template-uploads`);
  }

  createIventasTemplateUpload(request: FormData): Observable<IventasTemplateUpload> {
    return this.http.post<IventasTemplateUpload>(`${this.apiUrl}/dispatch/template-uploads`, request);
  }

  createDispatchTemplate(request: CampaignV2TemplateConfigRequest): Observable<CampaignV2DispatchTemplate> {
    return this.http.post<CampaignV2DispatchTemplate>(
      `${this.apiUrl}/dispatch/templates`, request,
    );
  }

  updateDispatchTemplate(id: number, request: CampaignV2TemplateConfigRequest): Observable<CampaignV2DispatchTemplate> {
    return this.http.put<CampaignV2DispatchTemplate>(
      `${this.apiUrl}/dispatch/templates/${id}`, request,
    );
  }

  createDispatchChannelBinding(request: CampaignV2ChannelBindingRequest): Observable<CampaignV2ChannelBinding> {
    return this.http.post<CampaignV2ChannelBinding>(
      `${this.apiUrl}/dispatch/channel-bindings`, request,
    );
  }

  updateDispatchChannelBinding(id: number, request: CampaignV2ChannelBindingRequest): Observable<CampaignV2ChannelBinding> {
    return this.http.put<CampaignV2ChannelBinding>(
      `${this.apiUrl}/dispatch/channel-bindings/${id}`, request,
    );
  }

  listBudgetRateRevisions(templateId?: number): Observable<CampaignV2BudgetRatesResponse> {
    const params = templateId ? new HttpParams().set('template_id', String(templateId)) : undefined;
    return this.http.get<CampaignV2BudgetRatesResponse>(
      `${this.apiUrl}/dispatch/cost-rates`, { params },
    );
  }

  registerBudgetRateRevision(request: CampaignV2BudgetRateRequest): Observable<CampaignV2BudgetRateRevision> {
    return this.http.post<CampaignV2BudgetRateRevision>(
      `${this.apiUrl}/dispatch/cost-rates`, request,
    );
  }

  reviewAmbiguousBranches(campaignId: number, page = 1): Observable<CampaignV2BranchReview> {
    return this.http.get<CampaignV2BranchReview>(
      `${this.apiUrl}/${campaignId}/preparation/branches`,
      { params: new HttpParams().set('page', String(page)).set('page_size', '25') },
    );
  }

  applyAmbiguousBranches(
    campaignId: number, request: CampaignV2PreparationApplyRequest,
  ): Observable<CampaignV2PreparationApplyResponse> {
    return this.http.post<CampaignV2PreparationApplyResponse>(
      `${this.apiUrl}/${campaignId}/preparation/branches/exclude`, request,
    );
  }

  reviewPreviousContacts(
    campaignId: number, sourceCampaignIds: number[],
  ): Observable<CampaignV2PreviousContactReview> {
    return this.http.post<CampaignV2PreviousContactReview>(
      `${this.apiUrl}/${campaignId}/preparation/previous/review`,
      { source_campaign_ids: sourceCampaignIds },
    );
  }

  applyPreviousContacts(
    campaignId: number, sourceCampaignIds: number[],
    request: CampaignV2PreparationApplyRequest,
  ): Observable<CampaignV2PreparationApplyResponse> {
    return this.http.post<CampaignV2PreparationApplyResponse>(
      `${this.apiUrl}/${campaignId}/preparation/previous/exclude`,
      { ...request, source_campaign_ids: sourceCampaignIds },
    );
  }

  previewQaManual(
    request: CampaignV2QaManualBaseRequest,
  ): Observable<CampaignV2QaManualPreview> {
    return this.http.post<CampaignV2QaManualPreview>(
      `${this.apiUrl}/qa-manual/preview`, request,
    );
  }

  freezeQaManual(
    request: CampaignV2QaManualFreezeRequest,
  ): Observable<CampaignV2QaManualFrozen> {
    return this.http.post<CampaignV2QaManualFrozen>(
      `${this.apiUrl}/qa-manual/freeze`, request,
    );
  }

  listPortfolioReview(): Observable<CampaignV2PortfolioReviewResponse> {
    return this.http.get<CampaignV2PortfolioReviewResponse>(
      `${this.apiUrl}/dispatch/portfolio-review`,
    );
  }

  listChannelPortfolioEvidence(): Observable<CampaignV2ChannelPortfolioEvidenceResponse> {
    return this.http.get<CampaignV2ChannelPortfolioEvidenceResponse>(
      `${this.apiUrl}/dispatch/channel-portfolio-evidence`,
    );
  }

  registerChannelPortfolioEvidence(
    request: CampaignV2ChannelPortfolioEvidenceRequest,
  ): Observable<CampaignV2ChannelPortfolioEvidence> {
    return this.http.post<CampaignV2ChannelPortfolioEvidence>(
      `${this.apiUrl}/dispatch/channel-portfolio-evidence`, request,
    );
  }

  listPortfolioReferences(): Observable<CampaignV2PortfolioReferencesResponse> {
    return this.http.get<CampaignV2PortfolioReferencesResponse>(
      `${this.apiUrl}/dispatch/portfolio-references`,
    );
  }

  registerPortfolioReference(
    request: CampaignV2PortfolioReferenceRequest,
  ): Observable<CampaignV2PortfolioReference> {
    return this.http.post<CampaignV2PortfolioReference>(
      `${this.apiUrl}/dispatch/portfolio-references`, request,
    );
  }

  listQuotaEvidence(): Observable<CampaignV2QuotaEvidence> {
    return this.http.get<CampaignV2QuotaEvidence>(
      `${this.apiUrl}/dispatch/quota-evidence`,
    );
  }

  registerQuotaPolicy(payload: CampaignV2QuotaPolicyRequest): Observable<CampaignV2QuotaPolicyRevision> {
    return this.http.post<CampaignV2QuotaPolicyRevision>(
      `${this.apiUrl}/dispatch/quota-policies`, payload,
    );
  }

  registerQuotaAttestation(payload: CampaignV2QuotaAttestationRequest): Observable<CampaignV2QuotaAttestation> {
    return this.http.post<CampaignV2QuotaAttestation>(
      `${this.apiUrl}/dispatch/quota-attestations`, payload,
    );
  }

  getGovernedApproval(campaignId: number): Observable<CampaignV2GovernedApprovalState> {
    return this.http.get<CampaignV2GovernedApprovalState>(
      `${this.apiUrl}/${campaignId}/dispatch/approval`,
    );
  }

  approveGovernedCampaign(
    campaignId: number, payload: CampaignV2GovernedApprovalRequest,
  ): Observable<CampaignV2GovernedApprovalCreated> {
    return this.http.post<CampaignV2GovernedApprovalCreated>(
      `${this.apiUrl}/${campaignId}/dispatch/approval`, payload,
    );
  }

  reauthorizeGovernedCampaign(campaignId: number, payload: {
    previous_approval_id: number;
    expected_manifest_digest: string;
    confirmation: string;
  }): Observable<{new_approval_id: number; new_execution_id: number; ready_batches: number; held_batches: number; expires_at: string}> {
    return this.http.post<{new_approval_id: number; new_execution_id: number; ready_batches: number; held_batches: number; expires_at: string}>(
      `${this.apiUrl}/${campaignId}/dispatch/reauthorize`, payload,
    );
  }

  materializeGovernedCampaign(campaignId: number): Observable<CampaignV2GovernedMaterialize> {
    return this.http.post<CampaignV2GovernedMaterialize>(
      `${this.apiUrl}/${campaignId}/dispatch/materialize`, {},
    );
  }

  getGovernedExecution(campaignId: number): Observable<
    CampaignV2GovernedExecutionReview | CampaignV2GovernedExecutionReviewReady
  > {
    return this.http.get<CampaignV2GovernedExecutionReview | CampaignV2GovernedExecutionReviewReady>(
      `${this.apiUrl}/${campaignId}/dispatch/execution`,
    );
  }

  authorizeGovernedCampaign(
    campaignId: number, payload: CampaignV2GovernedAuthorizeRequest,
  ): Observable<CampaignV2GovernedAuthorizedResponse> {
    return this.http.post<CampaignV2GovernedAuthorizedResponse>(
      `${this.apiUrl}/${campaignId}/dispatch/authorize`, payload,
    );
  }

  executeGovernedChild(
    campaignId: number, payload: CampaignV2GovernedExecuteRequest,
  ): Observable<CampaignV2GovernedExecuteResult> {
    return this.http.post<CampaignV2GovernedExecuteResult>(
      `${this.apiUrl}/${campaignId}/dispatch/execute`, payload,
    );
  }

  sendCobranza(campaignId: number, operatorPassword: string): Observable<{
    campaign_id: number; job_id: number; status: string; recipient_count: number; branch_count: number;
  }> {
    return this.http.post<{
      campaign_id: number; job_id: number; status: string; recipient_count: number; branch_count: number;
    }>(`${this.apiUrl}/${campaignId}/cobranza/send`, {
      operator_password: operatorPassword, confirmed: true,
    });
  }

  startBackgroundJob(campaignId: number, payload: BackgroundDispatchStartRequest): Observable<BackgroundDispatchJob> {
    return this.http.post<BackgroundDispatchJob>(`${this.apiUrl}/${campaignId}/dispatch/jobs`, payload);
  }

  getBackgroundJob(campaignId: number, jobId: number): Observable<BackgroundDispatchJob> {
    return this.http.get<BackgroundDispatchJob>(`${this.apiUrl}/${campaignId}/dispatch/jobs/${jobId}`);
  }

  listMyBackgroundJobs(): Observable<BackgroundDispatchJobsResponse> {
    return this.http.get<BackgroundDispatchJobsResponse>(`${this.apiUrl}/dispatch/jobs/mine`);
  }

  resolveUnattemptedBackgroundJob(campaignId: number, jobId: number, payload: {
    confirmation: string; operator_password: string;
  }): Observable<{job_id: number; status: string; requires_reauthorization: boolean; provider_calls: 0}> {
    return this.http.post<{job_id: number; status: string; requires_reauthorization: boolean; provider_calls: 0}>(
      `${this.apiUrl}/${campaignId}/dispatch/jobs/${jobId}/resolve-unattempted`, payload,
    );
  }

  stopBackgroundJob(campaignId: number, jobId: number): Observable<BackgroundDispatchJob> {
    return this.http.post<BackgroundDispatchJob>(
      `${this.apiUrl}/${campaignId}/dispatch/jobs/${jobId}/stop`, {},
    );
  }

  getGovernedMonitor(campaignId: number): Observable<CampaignV2GovernedMonitor> {
    return this.http.get<CampaignV2GovernedMonitor>(
      `${this.apiUrl}/${campaignId}/dispatch/monitor`,
    );
  }

  getDispatchBatchState(campaignId: number): Observable<CampaignV2SubmitState> {
    return this.http.get<CampaignV2SubmitState>(
      `${this.apiUrl}/${campaignId}/dispatch/batches`,
    );
  }

  previewFailedRecovery(campaignId: number): Observable<CampaignV2FailedRecoveryPreview> {
    return this.http.get<CampaignV2FailedRecoveryPreview>(
      `${this.apiUrl}/${campaignId}/dispatch/failed/preview`,
    );
  }

  freezeFailedRecovery(
    campaignId: number, preview: CampaignV2FailedRecoveryPreview,
  ): Observable<CampaignV2FailedRecoveryFrozen> {
    return this.http.post<CampaignV2FailedRecoveryFrozen>(
      `${this.apiUrl}/${campaignId}/dispatch/failed/freeze`,
      {
        expected_candidate_fingerprint: preview.candidate_fingerprint,
        expected_recipient_count: preview.recipient_count,
      },
    );
  }

  registerProviderTemplateEvidence(
    campaignId: number,
    templateId: number,
    inventory: unknown[],
    observedAt: string,
    sourceReference: string,
  ): Observable<CampaignV2TemplateEvidenceResult> {
    return this.http.post<CampaignV2TemplateEvidenceResult>(
      `${this.apiUrl}/${campaignId}/dispatch/template-evidence`,
      {
        template_id: templateId,
        inventory,
        observed_at: observedAt,
        source_reference: sourceReference,
        confirmed_provider_capture: true,
      },
    );
  }

  preflightCampaign(
    campaignId: number,
    templateId: number,
  ): Observable<CampaignV2PreflightResponse> {
    return this.http.post<CampaignV2PreflightResponse>(
      `${this.apiUrl}/${campaignId}/preflight`,
      { template_id: templateId },
    );
  }

  submitCampaign(
    campaignId: number,
    templateId: number,
    expectedDispatchFingerprint: string,
  ): Observable<CampaignV2SubmitResponse> {
    return this.http.post<CampaignV2SubmitResponse>(
      `${this.apiUrl}/${campaignId}/submit`,
      {
        template_id: templateId,
        expected_dispatch_fingerprint: expectedDispatchFingerprint,
      },
    );
  }

  exportCampaignDeliveryPackage(campaignId: number): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/${campaignId}/export-package`,
      { responseType: 'blob' },
    );
  }

  exportCampaignSendablePackage(campaignId: number): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/${campaignId}/sendable-export-package`,
      { responseType: 'blob' },
    );
  }

  listRecipients(
    campaignId: number,
    page: number,
    pageSize: number,
    providerStatus: CampaignV2RecipientProviderStatusCode | 'ALL' = 'ALL',
  ): Observable<CampaignV2RecipientPage> {
    let params = new HttpParams()
      .set('page', String(page))
      .set('page_size', String(pageSize));
    if (providerStatus !== 'ALL') {
      params = params.set('provider_status', providerStatus);
    }

    return this.http.get<CampaignV2RecipientPage>(
      `${this.apiUrl}/${campaignId}/recipients`,
      { params },
    );
  }

  previewFollowup(
    campaignId: number,
    selectedStatuses: ReadonlyArray<CampaignV2FollowupStatus>,
    expectedSnapshotId: number | null = null,
  ): Observable<CampaignV2FollowupPreview> {
    const body: {
      selected_statuses: CampaignV2FollowupStatus[];
      expected_snapshot_id?: number;
    } = {
      selected_statuses: [...selectedStatuses],
    };
    if (expectedSnapshotId !== null) {
      body.expected_snapshot_id = expectedSnapshotId;
    }
    return this.http.post<CampaignV2FollowupPreview>(
      `${this.apiUrl}/${campaignId}/followup/preview`, body,
    );
  }

  freezeFollowup(
    campaignId: number,
    name: string,
    preview: CampaignV2FollowupPreview,
  ): Observable<CampaignV2FollowupFrozen> {
    return this.http.post<CampaignV2FollowupFrozen>(
      `${this.apiUrl}/${campaignId}/followup/freeze`, {
        name,
        selected_statuses: [...preview.selected_statuses],
        source_snapshot_id: preview.source_snapshot_id,
        expected_preview_fingerprint: preview.preview_fingerprint,
        expected_recipient_count: preview.candidate_count,
      },
    );
  }

  getRecipient(
    campaignId: number,
    recipientId: number,
  ): Observable<CampaignV2RecipientDetail> {
    return this.http.get<CampaignV2RecipientDetail>(
      `${this.apiUrl}/${campaignId}/recipients/${recipientId}`,
    );
  }

  listUnclassifiedTariffs(
    audience: CampaignV2AudienceDefinitionRequest,
  ): Observable<CampaignV2UnclassifiedTariffsResponse> {
    let params = new HttpParams().set('source', audience.source);
    if (audience.expiration_date_from) {
      params = params.set('expiration_date_from', audience.expiration_date_from);
    }
    if (audience.expiration_date_to) {
      params = params.set('expiration_date_to', audience.expiration_date_to);
    }
    return this.http.get<CampaignV2UnclassifiedTariffsResponse>(
      `${this.apiUrl}/tariffs/unclassified`,
      { params },
    );
  }

  classifyTariff(
    tarifaKey: string,
    request: CampaignV2TariffClassificationRequest,
    audience: CampaignV2AudienceDefinitionRequest,
  ): Observable<CampaignV2TariffClassificationResult> {
    let params = new HttpParams().set('source', audience.source);
    if (audience.expiration_date_from) {
      params = params.set('expiration_date_from', audience.expiration_date_from);
    }
    if (audience.expiration_date_to) {
      params = params.set('expiration_date_to', audience.expiration_date_to);
    }
    return this.http.put<CampaignV2TariffClassificationResult>(
      `${this.apiUrl}/tariffs/${encodeURIComponent(tarifaKey)}/classification`,
      request,
      { params },
    );
  }

  getCampaignReport(campaignId: number): Observable<CampaignV2IndividualReport> {
    return this.http.get<CampaignV2IndividualReport>(
      `${this.apiUrl}/${campaignId}/report`,
    );
  }

  getPerformance(from: string, to: string): Observable<CampaignV2PerformanceReport> {
    return this.http.get<CampaignV2PerformanceReport>(
      `${this.apiUrl}/performance`,
      { params: new HttpParams().set('from', from).set('to', to) },
    );
  }

  getReporting(
    filters: CampaignV2ReportingFilters,
  ): Observable<CampaignV2ConsolidatedReport> {
    return this.http.get<CampaignV2ConsolidatedReport>(
      `${this.apiUrl}/reporting`,
      { params: this.buildReportingParams(filters) },
    );
  }

  exportReporting(filters: CampaignV2ReportingFilters): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/reporting/export`,
      {
        params: this.buildReportingParams(filters),
        responseType: 'blob',
      },
    );
  }

  exportCampaignReport(campaignId: number): Observable<Blob> {
    const params = new HttpParams().set('campaign_id', String(campaignId));
    return this.http.get(
      `${this.apiUrl}/reporting/export`,
      {
        params,
        responseType: 'blob',
      },
    );
  }

  private buildReportingParams(
    filters: CampaignV2ReportingFilters,
  ): HttpParams {
    let params = new HttpParams();
    const entries: Array<[string, string | null | undefined]> = [
      ['observed_from', filters.observed_from],
      ['observed_to', filters.observed_to],
      ['purpose', filters.purpose],
      ['source', filters.source],
      ['provider', filters.provider],
      ['snapshot_status', filters.snapshot_status],
    ];
    for (const [key, value] of entries) {
      if (value !== null && value !== undefined && value !== '') {
        params = params.set(key, value);
      }
    }
    return params;
  }

  updatePurpose(
    campaignId: number,
    purpose: CampaignV2Purpose,
  ): Observable<CampaignV2CampaignDetail> {
    return this.http.patch<CampaignV2CampaignDetail>(
      `${this.apiUrl}/${campaignId}/purpose`,
      { purpose },
    );
  }
}
