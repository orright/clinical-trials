import type { EligibilityImpact } from "@/components/ui/status-badge";
import {
  API_BASE,
  ApiError,
  apiFetch,
  getAuthSession,
  parseErrorDetail,
  tryRefreshSession,
} from "@/lib/api-client";

export interface ApiReportEvidenceItem {
  document_id: string;
  file_name: string;
  page: number;
  quote: string;
}

export interface ApiReportCriterionRow {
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
  verdict_icon: string;
  verdict_tone: "pass" | "fail" | "warn" | "muted";
  verdict_label: string;
  reasoning: string;
  evidences: ApiReportEvidenceItem[];
  deterministic_check: Record<string, unknown> | null;
  human_verdict: EligibilityImpact | null;
  human_note: string | null;
  human_reviewer_name: string | null;
  human_reviewed_at: string | null;
  needs_re_review: boolean;
  inherited_from_run_id: string | null;
}

export interface ApiReportDocumentSummary {
  document_id: string;
  original_filename: string;
  document_category: string;
  page_count: number;
  valid_page_count: number;
  filtered_page_count: number;
  parse_provider: string;
}

export interface ApiReportMissingItem {
  source: string;
  code: string;
  title: string;
  reason: string;
}

export interface ApiReportQueryItem {
  query_code: string;
  text: string;
  status: string;
  created_by_name: string;
  created_at: string;
}

export interface ApiReportPayload {
  report_title: string;
  study_id: string;
  study_code: string;
  study_name: string;
  site_id: string;
  site_code: string;
  site_name: string;
  case_id: string;
  screening_id: string;
  workflow_status: string;
  workflow_status_zh: string;
  review_status: "pending" | "in_review" | "reviewed";
  review_status_zh: string;
  derived_sex: string;
  derived_age_label: string;
  icf_date: string | null;
  icf_verified: boolean;
  screening_date: string;
  review_date: string | null;
  planned_dosing_date: string | null;
  run_id: string;
  run_number: number;
  criteria_version_label: string;
  protocol_version: string | null;
  llm_provider: string;
  llm_model: string;
  overall_conclusion: string;
  overall_conclusion_zh: string;
  run_completed_at: string | null;
  generated_at: string;
  stats: {
    total_criteria: number;
    inclusion_passed: number;
    inclusion_total: number;
    exclusion_cleared: number;
    exclusion_triggered: number;
    pending_pi_count: number;
    uncertain_count: number;
    insufficient_count: number;
    human_overridden_count: number;
  };
  patient_profile: {
    demographics: string;
    core_diagnosis_and_status: string;
  };
  key_risk_alerts: string[];
  missing_materials: string[];
  final_conclusion: {
    recommendation_code: string;
    recommendation_label: string;
    reason: string;
  };
  documents: ApiReportDocumentSummary[];
  identity_alert_level: string;
  identity_discrepancies: Array<{ severity?: string; code?: string; message?: string }>;
  queries: ApiReportQueryItem[];
  missing_items: ApiReportMissingItem[];
  inclusion_items: ApiReportCriterionRow[];
  exclusion_items: ApiReportCriterionRow[];
  gcp_disclaimer: string;
}

export interface ApiReportArchiveItem {
  case_id: string;
  screening_id: string;
  site_code: string;
  site_name: string;
  workflow_status: string;
  workflow_status_zh: string;
  review_status: "pending" | "in_review" | "reviewed";
  review_status_zh: string;
  review_date: string | null;
  protocol_version: string | null;
  derived_sex: string;
  derived_age_label: string;
  document_count: number;
  valid_pages: number;
  total_pages: number;
  latest_run_id: string | null;
  latest_run_number: number | null;
  criteria_version_label: string | null;
  overall_conclusion: string | null;
  overall_conclusion_zh: string | null;
  updated_at: string;
}

export async function fetchStudyReportsApi(studyId: string): Promise<ApiReportArchiveItem[]> {
  return apiFetch<ApiReportArchiveItem[]>(`/studies/${studyId}/reports`);
}

export async function fetchCaseReportApi(
  caseId: string,
  runId?: string | null,
): Promise<ApiReportPayload> {
  const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
  return apiFetch<ApiReportPayload>(`/cases/${caseId}/report${qs}`);
}

export async function downloadCaseReportApi(
  caseId: string,
  format: "pdf" | "markdown" | "json",
  fallbackName: string,
  runId?: string | null,
  retryOn401 = true,
): Promise<{ filename: string; engine: string }> {
  const session = getAuthSession();
  const headers = new Headers();
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }
  const params = new URLSearchParams({ format });
  if (runId) params.set("run_id", runId);

  const resp = await fetch(`${API_BASE}/cases/${caseId}/report/export?${params.toString()}`, {
    method: "GET",
    headers,
    credentials: "include",
  });

  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return downloadCaseReportApi(caseId, format, fallbackName, runId, false);
    }
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }

  const disposition = resp.headers.get("Content-Disposition") ?? "";
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const filename = utf8Match ? decodeURIComponent(utf8Match[1]) : fallbackName;
  const engine = resp.headers.get("X-Report-Engine") ?? format;

  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return { filename, engine };
}
