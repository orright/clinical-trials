import { apiFetch, type ApiSite, type ApiStudy } from "@/lib/api-client";

export interface ApiOrgOverview {
  id: string;
  code: string;
  name: string;
  created_at: string;
  user_count: number;
  study_count: number;
  site_count: number;
  case_count: number;
  can_manage_org: boolean;
}

export interface ApiOrgDirectoryItem {
  id: string;
  code: string;
  name: string;
  created_at: string;
  user_count: number;
  study_count: number;
  site_count: number;
  case_count: number;
  is_current: boolean;
}

export interface ApiStudyDeleteReceipt {
  study_id: string;
  code: string;
  deleted_cases: number;
  purged_storage_objects: number;
}

export interface ApiOrgUser {
  id: string;
  email: string;
  full_name: string;
  is_org_admin: boolean;
  is_active: boolean;
  locked_until: string | null;
  membership_count: number;
  created_at: string;
}

export type StudyRoleCode = "admin" | "pm" | "cra" | "crc" | "auditor";

export interface ApiStudyMembership {
  id: string;
  user_id: string;
  study_id: string;
  site_id: string | null;
  role: StudyRoleCode;
  unredacted_pii_view: boolean;
  user_email: string;
  user_full_name: string;
  user_is_active: boolean;
  site_code: string | null;
  site_name: string | null;
}

export async function fetchOrgOverviewApi(): Promise<ApiOrgOverview> {
  return apiFetch<ApiOrgOverview>("/org");
}

export async function updateOrgProfileApi(name: string): Promise<ApiOrgOverview> {
  return apiFetch<ApiOrgOverview>("/org", {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
}

export async function fetchOrgDirectoryApi(): Promise<ApiOrgDirectoryItem[]> {
  return apiFetch<ApiOrgDirectoryItem[]>("/org/list");
}

export async function createOrgApi(payload: {
  code: string;
  name: string;
  admin_email?: string;
  admin_full_name?: string;
  admin_password?: string;
}): Promise<ApiOrgDirectoryItem> {
  return apiFetch<ApiOrgDirectoryItem>("/org", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function deleteOrgApi(orgId: string): Promise<void> {
  await apiFetch<void>(`/org/${orgId}`, { method: "DELETE" });
}

export async function fetchOrgUsersApi(): Promise<ApiOrgUser[]> {
  return apiFetch<ApiOrgUser[]>("/org/users");
}

export async function createOrgUserApi(payload: {
  email: string;
  full_name: string;
  password: string;
  is_org_admin: boolean;
}): Promise<ApiOrgUser> {
  return apiFetch<ApiOrgUser>("/org/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateOrgUserApi(
  userId: string,
  payload: {
    full_name?: string;
    is_active?: boolean;
    is_org_admin?: boolean;
    unlock_account?: boolean;
    new_password?: string;
  },
): Promise<ApiOrgUser> {
  return apiFetch<ApiOrgUser>(`/org/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function createStudyApi(payload: {
  code: string;
  name: string;
  sponsor_name?: string;
  principal_investigator?: string;
  strict_pii_redaction: boolean;
}): Promise<ApiStudy> {
  return apiFetch<ApiStudy>("/studies", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateStudyApi(
  studyId: string,
  payload: {
    name?: string;
    sponsor_name?: string;
    principal_investigator?: string;
    strict_pii_redaction?: boolean;
  },
): Promise<ApiStudy> {
  return apiFetch<ApiStudy>(`/studies/${studyId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteStudyApi(studyId: string): Promise<ApiStudyDeleteReceipt> {
  return apiFetch<ApiStudyDeleteReceipt>(`/studies/${studyId}`, {
    method: "DELETE",
  });
}

export async function createSiteApi(
  studyId: string,
  payload: {
    code: string;
    name: string;
    coordinator_name: string;
    principal_investigator?: string;
  },
): Promise<ApiSite> {
  return apiFetch<ApiSite>(`/studies/${studyId}/sites`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateSiteApi(
  studyId: string,
  siteId: string,
  payload: {
    name?: string;
    coordinator_name?: string;
    principal_investigator?: string;
  },
): Promise<ApiSite> {
  return apiFetch<ApiSite>(`/studies/${studyId}/sites/${siteId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function fetchStudyMembershipsApi(studyId: string): Promise<ApiStudyMembership[]> {
  return apiFetch<ApiStudyMembership[]>(`/studies/${studyId}/memberships`);
}

export async function grantStudyMembershipApi(
  studyId: string,
  payload: {
    user_id: string;
    site_id: string | null;
    role: StudyRoleCode;
    unredacted_pii_view: boolean;
  },
): Promise<void> {
  await apiFetch(`/studies/${studyId}/memberships`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function revokeStudyMembershipApi(
  studyId: string,
  membershipId: string,
): Promise<void> {
  await apiFetch(`/studies/${studyId}/memberships/${membershipId}`, {
    method: "DELETE",
  });
}
