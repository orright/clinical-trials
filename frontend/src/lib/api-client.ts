export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

const SESSION_KEY = "cra_ssistant_auth_session_v1";

export interface ApiMembership {
  study_id: string;
  site_id: string | null;
  role: string;
  unredacted_pii_view: boolean;
}

export interface ApiUserProfile {
  id: string;
  tenant_id: string;
  tenant_name: string;
  tenant_code?: string;
  email: string;
  full_name: string;
  is_tenant_admin: boolean;
  role_label: string;
  memberships: ApiMembership[];
}

export interface AuthSession {
  accessToken: string;
  user: ApiUserProfile;
}

export interface ApiSite {
  id: string;
  code: string;
  name: string;
  coordinator_name: string;
  principal_investigator?: string;
}

export interface ApiStudyCaseStats {
  total_cases: number;
  pending_cases: number;
  in_review_cases: number;
  reviewed_cases: number;
  report_ready_cases: number;
  latest_report_at: string | null;
  latest_activity_at: string | null;
}

export interface ApiStudy {
  id: string;
  code: string;
  name: string;
  tenant_name?: string;
  tenant_code?: string;
  sponsor_name?: string;
  principal_investigator?: string;
  display_pi?: string;
  strict_pii_redaction: boolean;
  sites: ApiSite[];
  active_version_label: string | null;
  active_protocol_version?: string | null;
  active_version_published_at: string | null;
  case_stats?: ApiStudyCaseStats;
  user_roles?: string[];
  is_study_wide_scope?: boolean;
  has_unredacted_pii_access?: boolean;
}

export interface ApiCriterion {
  id: string;
  code: string;
  criterion_type: "inclusion" | "exclusion";
  sort_order: number;
  text: string;
  evidence_policy: string;
  metadata: Record<string, unknown>;
}

export interface ApiCriteriaVersion {
  id: string;
  study_id: string;
  version_label: string;
  protocol_version: string | null;
  status: "draft" | "published";
  published_at: string | null;
  created_at: string;
  criteria: ApiCriterion[];
}

export interface ApiDocxParseSummary {
  inclusion_count: number;
  exclusion_count: number;
  total_count: number;
  table_count: number;
  skipped_rows: number;
  warning_count: number;
}

export interface ApiParsedCriterionPreview {
  code: string;
  criterion_type: "inclusion" | "exclusion";
  sort_order: number;
  text: string;
  evidence_policy: string;
  note: string | null;
  metadata: Record<string, unknown>;
}

export interface ApiCriteriaDocxParseResult {
  filename: string;
  detected_version_label: string | null;
  version_source: "body" | "header" | "filename" | "footer" | null;
  form_title: string | null;
  document_meta: Record<string, string>;
  summary: ApiDocxParseSummary;
  warnings: string[];
  criteria: ApiParsedCriterionPreview[];
  payload: Record<string, unknown>;
}

export interface ApiAuditLog {
  id: string;
  event_code: string;
  created_at: string;
  study_id?: string | null;
  actor_name: string;
  actor_role: string;
  action_code: string;
  action_label: string;
  target_label: string;
  detail: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function isAccessTokenFresh(token: string, skewSeconds = 15): boolean {
  try {
    const parts = token.split(".");
    if (parts.length !== 3 || !parts[1]) return false;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, "=");
    const payload = JSON.parse(window.atob(padded)) as { exp?: unknown };
    if (typeof payload.exp !== "number") return false;
    return payload.exp * 1000 > Date.now() + skewSeconds * 1000;
  } catch {
    return false;
  }
}

export function getAuthSession(): AuthSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as AuthSession;
    if (!parsed?.accessToken || !parsed?.user?.id) return null;
    if (!isAccessTokenFresh(parsed.accessToken)) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function saveAuthSession(session: AuthSession | null): void {
  if (typeof window === "undefined") return;
  try {
    if (session === null) {
      window.sessionStorage.removeItem(SESSION_KEY);
    } else {
      window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
    }
    window.dispatchEvent(new Event("cra-auth-changed"));
  } catch {
    // Ignore storage errors
  }
}

export async function parseErrorDetail(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: string };
    if (typeof data.detail === "string") return data.detail;
  } catch {
    // Non-JSON error body
  }
  return `请求失败 (${resp.status})`;
}

let refreshInFlight: Promise<AuthSession | null> | null = null;

export async function tryRefreshSession(): Promise<AuthSession | null> {
  if (refreshInFlight) {
    return refreshInFlight;
  }
  refreshInFlight = (async () => {
    try {
      const resp = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!resp.ok) {
        saveAuthSession(null);
        return null;
      }
      const data = (await resp.json()) as {
        access_token: string;
        user: ApiUserProfile;
      };
      const next: AuthSession = { accessToken: data.access_token, user: data.user };
      saveAuthSession(next);
      return next;
    } catch {
      return null;
    }
  })().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const session = getAuthSession();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return apiFetch<T>(path, init, false);
    }
  }

  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export async function loginApi(email: string, password: string): Promise<AuthSession> {
  const data = await apiFetch<{ access_token: string; user: ApiUserProfile }>(
    "/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    false,
  );
  const session: AuthSession = { accessToken: data.access_token, user: data.user };
  saveAuthSession(session);
  return session;
}

export async function logoutApi(): Promise<void> {
  try {
    await apiFetch<void>("/auth/logout", { method: "POST" }, false);
  } finally {
    saveAuthSession(null);
  }
}

export async function fetchStudiesApi(): Promise<ApiStudy[]> {
  return apiFetch<ApiStudy[]>("/studies");
}

export async function fetchCriteriaVersionsApi(
  studyId: string,
): Promise<ApiCriteriaVersion[]> {
  return apiFetch<ApiCriteriaVersion[]>(`/studies/${studyId}/criteria-versions`);
}

export async function createCriteriaDraftApi(
  studyId: string,
  versionLabel: string,
  cloneFromVersionId?: string,
  protocolVersion?: string | null,
): Promise<ApiCriteriaVersion> {
  return apiFetch<ApiCriteriaVersion>(`/studies/${studyId}/criteria-versions`, {
    method: "POST",
    body: JSON.stringify({
      version_label: versionLabel,
      protocol_version: protocolVersion ?? null,
      clone_from_version_id: cloneFromVersionId ?? null,
    }),
  });
}

export async function updateCriteriaVersionProtocolApi(
  studyId: string,
  versionId: string,
  protocolVersion: string | null,
): Promise<ApiCriteriaVersion> {
  return apiFetch<ApiCriteriaVersion>(
    `/studies/${studyId}/criteria-versions/${versionId}`,
    {
      method: "PATCH",
      body: JSON.stringify({
        protocol_version: protocolVersion?.trim() || null,
      }),
    },
  );
}

export async function importCriteriaJsonApi(
  studyId: string,
  versionLabel: string,
  payload: Record<string, unknown>,
  autoPublish = false,
  protocolVersion?: string | null,
): Promise<ApiCriteriaVersion> {
  return apiFetch<ApiCriteriaVersion>(
    `/studies/${studyId}/criteria-versions/import-json`,
    {
      method: "POST",
      body: JSON.stringify({
        version_label: versionLabel,
        protocol_version: protocolVersion?.trim() || null,
        payload,
        auto_publish: autoPublish,
      }),
    },
  );
}

export async function parseCriteriaDocxApi(
  studyId: string,
  file: File,
): Promise<ApiCriteriaDocxParseResult> {
  const form = new FormData();
  form.append("file", file);
  return apiFetch<ApiCriteriaDocxParseResult>(
    `/studies/${studyId}/criteria-versions/parse-docx`,
    {
      method: "POST",
      body: form,
    },
  );
}

export async function importCriteriaDocxApi(
  studyId: string,
  file: File,
  versionLabel: string,
  autoPublish = false,
): Promise<ApiCriteriaVersion> {
  const form = new FormData();
  form.append("file", file);
  form.append("version_label", versionLabel);
  form.append("auto_publish", autoPublish ? "true" : "false");
  return apiFetch<ApiCriteriaVersion>(
    `/studies/${studyId}/criteria-versions/import-docx`,
    {
      method: "POST",
      body: form,
    },
  );
}

export async function publishCriteriaVersionApi(
  studyId: string,
  versionId: string,
): Promise<ApiCriteriaVersion> {
  return apiFetch<ApiCriteriaVersion>(
    `/studies/${studyId}/criteria-versions/${versionId}/publish`,
    { method: "POST" },
  );
}

export async function deleteCriteriaVersionApi(
  studyId: string,
  versionId: string,
): Promise<void> {
  await apiFetch<void>(`/studies/${studyId}/criteria-versions/${versionId}`, {
    method: "DELETE",
  });
}

export async function fetchAuditLogsApi(params: {
  keyword?: string;
  role?: string;
  studyId?: string;
}): Promise<ApiAuditLog[]> {
  const sp = new URLSearchParams();
  if (params.keyword?.trim()) sp.set("keyword", params.keyword.trim());
  if (params.role && params.role !== "all") sp.set("role", params.role);
  if (params.studyId?.trim()) sp.set("study_id", params.studyId.trim());
  const qs = sp.toString();
  return apiFetch<ApiAuditLog[]>(`/audit/logs${qs ? `?${qs}` : ""}`);
}

async function apiFetchText(
  path: string,
  init: RequestInit = {},
  retryOn401 = true,
): Promise<string> {
  const session = getAuthSession();
  const headers = new Headers(init.headers);
  if (session?.accessToken) {
    headers.set("Authorization", `Bearer ${session.accessToken}`);
  }
  const resp = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });
  if (resp.status === 401 && retryOn401) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return apiFetchText(path, init, false);
    }
  }
  if (!resp.ok) {
    throw new ApiError(resp.status, await parseErrorDetail(resp));
  }
  return resp.text();
}

export async function downloadAuditCsvApi(params: {
  keyword?: string;
  role?: string;
  studyId?: string;
}): Promise<string> {
  const sp = new URLSearchParams();
  if (params.keyword?.trim()) sp.set("keyword", params.keyword.trim());
  if (params.role && params.role !== "all") sp.set("role", params.role);
  if (params.studyId?.trim()) sp.set("study_id", params.studyId.trim());
  const qs = sp.toString();
  return apiFetchText(`/audit/logs/export.csv${qs ? `?${qs}` : ""}`);
}
