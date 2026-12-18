import type { EligibilityImpact } from "@/components/ui/status-badge";
import type { ApiCaseDetail } from "@/lib/api-cases";
import { apiFetch } from "@/lib/api-client";

export interface ApiDocumentPage {
  id: string;
  page_number: number;
  quality_status: "valid" | "accidental_photo" | "duplicate_page" | "low_quality";
  restored_by_human: boolean;
  ocr_provider: string;
  ocr_confidence: number;
  overlap_trimmed_chars: number;
  exif_stripped: boolean;
  redacted_text: string;
  raw_text: string | null;
}

export interface ApiEvidenceItem {
  document_id: string;
  file_name: string;
  page: number;
  quote: string;
  bbox?: number[] | null;
}

export interface ApiCriterionAssessment {
  id: string;
  criterion_id: string;
  criterion_code: string;
  criterion_type: "inclusion" | "exclusion";
  sort_order: number;
  criterion_text: string;
  evidence_policy: string;
  condition_match: string;
  eligibility_impact: EligibilityImpact;
  impact_label_zh: string;
  effective_impact: EligibilityImpact;
  effective_label_zh: string;
  deterministic_check: Record<string, unknown> | null;
  evidences: ApiEvidenceItem[];
  evidence_hash: string;
  reasoning: string;
  human_verdict: EligibilityImpact | null;
  human_note: string | null;
  human_reviewer_name: string | null;
  human_reviewed_at: string | null;
  inherited_from_run_id: string | null;
  needs_re_review: boolean;
}

export interface ApiAssessmentRunSummary {
  id: string;
  case_id: string;
  run_number: number;
  criteria_version_id: string;
  criteria_version_label: string;
  protocol_version?: string | null;
  frozen_document_ids: string[];
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  llm_provider: string;
  llm_model: string;
  overall_conclusion: string;
  error_message: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ApiAssessmentRunDetail extends ApiAssessmentRunSummary {
  clinical_facts: Record<string, unknown>;
  report_synthesis?: Record<string, unknown>;
  criteria_assessments: ApiCriterionAssessment[];
}

export interface ApiCaseQuery {
  id: string;
  case_id: string;
  query_code: string;
  text: string;
  status: string;
  created_by_name: string;
  created_at: string;
}

export async function fetchCaseByScreeningIdApi(screeningId: string): Promise<ApiCaseDetail> {
  return apiFetch<ApiCaseDetail>(`/cases/by-screening/${encodeURIComponent(screeningId)}`);
}

export async function fetchDocumentPagesApi(
  caseId: string,
  docId: string,
  includeRaw = false,
): Promise<ApiDocumentPage[]> {
  return apiFetch<ApiDocumentPage[]>(
    `/cases/${caseId}/documents/${docId}/pages?include_raw=${includeRaw ? "true" : "false"}`,
  );
}

export async function restoreFilteredPageApi(
  caseId: string,
  docId: string,
  pageNumber: number,
): Promise<ApiDocumentPage> {
  return apiFetch<ApiDocumentPage>(
    `/cases/${caseId}/documents/${docId}/pages/${pageNumber}/restore`,
    { method: "POST" },
  );
}

export async function startAssessmentRunApi(
  caseId: string,
  sync = true,
): Promise<ApiAssessmentRunDetail> {
  return apiFetch<ApiAssessmentRunDetail>(`/cases/${caseId}/runs?sync=${sync ? "true" : "false"}`, {
    method: "POST",
    body: JSON.stringify({}),
  });
}

export async function fetchAssessmentRunsApi(caseId: string): Promise<ApiAssessmentRunSummary[]> {
  return apiFetch<ApiAssessmentRunSummary[]>(`/cases/${caseId}/runs`);
}

export async function fetchAssessmentRunDetailApi(
  caseId: string,
  runId: string,
): Promise<ApiAssessmentRunDetail> {
  return apiFetch<ApiAssessmentRunDetail>(`/cases/${caseId}/runs/${runId}`);
}

export async function overrideCriterionApi(
  caseId: string,
  runId: string,
  criterionCode: string,
  humanVerdict: EligibilityImpact,
  humanNote: string,
): Promise<ApiCriterionAssessment> {
  return apiFetch<ApiCriterionAssessment>(
    `/cases/${caseId}/runs/${runId}/criteria/${encodeURIComponent(criterionCode)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ human_verdict: humanVerdict, human_note: humanNote }),
    },
  );
}

export async function transitionCaseWorkflowApi(
  caseId: string,
  targetStatus: "open" | "need_more_info" | "finalized" | "amended",
  expectedVersion: number,
  comment = "",
): Promise<{ case_id: string; workflow_status: string; version: number }> {
  return apiFetch(`/cases/${caseId}/workflow`, {
    method: "POST",
    body: JSON.stringify({
      target_status: targetStatus,
      expected_version: expectedVersion,
      comment,
    }),
  });
}

export async function fetchCaseQueriesApi(caseId: string): Promise<ApiCaseQuery[]> {
  return apiFetch<ApiCaseQuery[]>(`/cases/${caseId}/queries`);
}

export async function createCaseQueryApi(caseId: string, text: string): Promise<ApiCaseQuery> {
  return apiFetch<ApiCaseQuery>(`/cases/${caseId}/queries`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export async function revokeCaseQueryApi(caseId: string, queryId: string): Promise<void> {
  return apiFetch<void>(`/cases/${caseId}/queries/${queryId}`, { method: "DELETE" });
}
