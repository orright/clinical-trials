import {
  API_BASE,
  ApiError,
  apiFetch,
  getAuthSession,
  parseErrorDetail,
  tryRefreshSession,
} from "@/lib/api-client";

export interface ApiIdentityDiscrepancy {
  severity: "warning" | "critical";
  code: string;
  message: string;
  pages: string[];
}

export interface ApiDocument {
  id: string;
  case_id: string;
  original_filename: string;
  mime_type: string;
  detected_extension: string;
  file_size_bytes: number;
  sha256_hash: string;
  page_count: number;
  valid_page_count: number;
  filtered_page_count: number;
  parse_status: "uploading" | "verifying" | "parsing" | "parsed" | "failed" | "cancelled";
  parse_provider: string;
  error_message: string;
  document_category: string;
  created_at: string;
  updated_at: string;
}

export interface ApiCaseSummary {
  id: string;
  study_id: string;
  site_id: string;
  site_code: string;
  site_name: string;
  screening_id: string;
  screening_date: string;
  icf_date: string | null;
  planned_dosing_date: string | null;
  workflow_status: "open" | "need_more_info" | "finalized" | "amended" | "deleting";
  review_status: "pending" | "in_review" | "reviewed";
  review_status_zh: string;
  review_date: string | null;
  protocol_version: string | null;
  criteria_version_label: string | null;
  version: number;
  derived_sex: string;
  derived_age_label: string;
  identity_alert_level: "none" | "discrepancy" | "cross_patient_mismatch";
  identity_discrepancies: ApiIdentityDiscrepancy[];
  active_run_id?: string | null;
  document_count: number;
  total_pages: number;
  valid_pages: number;
  filtered_pages: number;
  parsing_documents: number;
  created_at: string;
  updated_at: string;
}

export interface ApiCaseDetail extends ApiCaseSummary {
  documents: ApiDocument[];
}

export interface ApiPurgeReceipt {
  case_id: string;
  screening_id: string;
  purged_storage_objects: number;
  status: string;
  deleted_at?: string | null;
  purge_after?: string | null;
  retention_days?: number | null;
}

export interface CaseSseEvent {
  id: string;
  event: string;
  data: Record<string, unknown>;
}

export async function fetchStudyCasesApi(studyId: string): Promise<ApiCaseSummary[]> {
  return apiFetch<ApiCaseSummary[]>(`/studies/${studyId}/cases`);
}

export async function createScreeningCaseApi(
  studyId: string,
  siteId: string,
  payload: {
    screening_id: string;
    screening_date: string;
    icf_date?: string | null;
    planned_dosing_date?: string | null;
  },
): Promise<ApiCaseDetail> {
  return apiFetch<ApiCaseDetail>(`/studies/${studyId}/sites/${siteId}/cases`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchCaseDetailApi(caseId: string): Promise<ApiCaseDetail> {
  return apiFetch<ApiCaseDetail>(`/cases/${caseId}`);
}

export async function purgeScreeningCaseApi(
  caseId: string,
  reason?: string,
): Promise<ApiPurgeReceipt> {
  return apiFetch<ApiPurgeReceipt>(`/cases/${caseId}`, {
    method: "DELETE",
    body: JSON.stringify({ reason: reason ?? "" }),
  });
}

export async function uploadCaseDocumentApi(
  caseId: string,
  file: File,
  retryOn401 = true,
): Promise<ApiDocument> {
  const session = getAuthSession();
  const headers = new Headers();
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }
  const form = new FormData();
  form.append("file", file);

  const resp = await fetch(`${API_BASE}/cases/${caseId}/documents/upload`, {
    method: "POST",
    headers,
    body: form,
    credentials: "include",
  });

  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return uploadCaseDocumentApi(caseId, file, false);
    }
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }
  return (await resp.json()) as ApiDocument;
}

export async function cancelDocumentParseApi(
  caseId: string,
  docId: string,
): Promise<ApiDocument> {
  return apiFetch<ApiDocument>(`/cases/${caseId}/documents/${docId}/cancel`, {
    method: "POST",
  });
}

export async function retryDocumentParseApi(
  caseId: string,
  docId: string,
  sync = false,
): Promise<ApiDocument> {
  return apiFetch<ApiDocument>(
    `/cases/${caseId}/documents/${docId}/retry?sync=${sync ? "true" : "false"}`,
    { method: "POST" },
  );
}

export async function fetchDocumentPageImageBlobApi(
  caseId: string,
  docId: string,
  pageNumber: number,
  retryOn401 = true,
): Promise<Blob> {
  const session = getAuthSession();
  const headers = new Headers();
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }
  const resp = await fetch(
    `${API_BASE}/cases/${caseId}/documents/${docId}/pages/${pageNumber}/image`,
    { method: "GET", headers, credentials: "include" },
  );
  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return fetchDocumentPageImageBlobApi(caseId, docId, pageNumber, false);
    }
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }
  return resp.blob();
}

export async function openOriginalDocumentFileApi(
  caseId: string,
  docId: string,
  filename: string,
  retryOn401 = true,
): Promise<void> {
  const session = getAuthSession();
  const headers = new Headers();
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }
  const resp = await fetch(`${API_BASE}/cases/${caseId}/documents/${docId}/file`, {
    method: "GET",
    headers,
    credentials: "include",
  });
  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return openOriginalDocumentFileApi(caseId, docId, filename, false);
    }
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const opened = window.open(url, "_blank", "noopener,noreferrer");
  if (!opened) {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/**
 * Authenticated SSE stream using fetch + ReadableStream with Authorization header
 * (never puts JWT in URL query params). Returns an abort function.
 */
export function subscribeCaseEvents(
  caseId: string,
  onEvent: (ev: CaseSseEvent) => void,
): () => void {
  const controller = new AbortController();

  void (async () => {
    const session = getAuthSession();
    if (!session?.accessToken) return;
    try {
      const resp = await fetch(`${API_BASE}/cases/${caseId}/events`, {
        headers: {
          Authorization: `Bearer ${session.accessToken}`,
          Accept: "text/event-stream",
        },
        credentials: "include",
        signal: controller.signal,
      });
      if (!resp.ok || !resp.body) return;

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (!controller.signal.aborted) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          let evId = "";
          let evType = "message";
          let dataRaw = "";
          for (const line of frame.split("\n")) {
            if (line.startsWith("id:")) evId = line.slice(3).trim();
            else if (line.startsWith("event:")) evType = line.slice(6).trim();
            else if (line.startsWith("data:")) dataRaw += line.slice(5).trim();
          }
          if (!dataRaw) continue;
          try {
            onEvent({
              id: evId,
              event: evType,
              data: JSON.parse(dataRaw) as Record<string, unknown>,
            });
          } catch {
            // Ignore malformed SSE frame
          }
        }
      }
    } catch {
      // Stream closed or aborted
    }
  })();

  return () => controller.abort();
}
