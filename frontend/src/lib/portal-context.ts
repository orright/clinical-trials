import type { ApiStudy, ApiUserProfile } from "@/lib/api-client";

const RECENT_STUDIES_PREFIX = "cra_recent_studies_v1:";
const MAX_RECENT_ITEMS = 5;

export interface RecentStudyRecord {
  studyId: string;
  lastTab: "review" | "reports";
  visitedAt: string;
}

export interface ResolvedRecentStudy {
  study: ApiStudy;
  lastTab: "review" | "reports";
  visitedAt: string | null;
}

export function canManageStudies(user: ApiUserProfile): boolean {
  if (user.is_tenant_admin) return true;
  return user.memberships.some(
    (m) => (m.role === "admin" || m.role === "pm") && m.site_id === null,
  );
}

export function canManageTenant(user: ApiUserProfile): boolean {
  return user.is_tenant_admin;
}

export function canViewAudit(user: ApiUserProfile): boolean {
  if (user.is_tenant_admin) return true;
  return user.memberships.some(
    (m) => m.role === "admin" || m.role === "pm" || m.role === "auditor",
  );
}

export function isReadOnlyAuditor(user: ApiUserProfile): boolean {
  if (user.is_tenant_admin) return false;
  return user.memberships.length > 0 && user.memberships.every((m) => m.role === "auditor");
}

export function describeUserScope(user: ApiUserProfile, studies: ApiStudy[]): string {
  if (user.is_tenant_admin) {
    return "作用域：当前租户全部试验项目与研究中心";
  }
  if (isReadOnlyAuditor(user)) {
    return `作用域：已授权 ${studies.length} 个项目只读审计（永禁查看未脱敏原件）`;
  }
  const hasStudyWide = user.memberships.some((m) => m.site_id === null);
  if (hasStudyWide) {
    return `作用域：已授权 ${studies.length} 个试验项目（全项目范围）`;
  }
  const siteLabels = Array.from(
    new Set(studies.flatMap((s) => s.sites.map((site) => `${site.code}（${site.name}）`))),
  );
  if (siteLabels.length === 1) {
    return `作用域：${siteLabels[0]}`;
  }
  if (siteLabels.length > 1) {
    return `作用域：${siteLabels.length} 个授权研究中心`;
  }
  return `作用域：已授权 ${studies.length} 个试验项目`;
}

export function resolveStudyVersionLabel(study: ApiStudy): string {
  return study.active_protocol_version || study.active_version_label || "未发布标准";
}

export function resolveStudyPi(study: ApiStudy): string {
  return study.display_pi || study.principal_investigator || "";
}

export function buildStudyHref(
  basePath: string,
  studyId?: string | null,
  extra?: Record<string, string | undefined>,
): string {
  const sp = new URLSearchParams();
  if (studyId && studyId.trim()) {
    sp.set("studyId", studyId.trim());
  }
  if (extra) {
    for (const [k, v] of Object.entries(extra)) {
      if (v && v.trim()) sp.set(k, v.trim());
    }
  }
  const qs = sp.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

export function recordRecentStudy(
  userId: string,
  studyId: string,
  lastTab: "review" | "reports" = "review",
): void {
  if (typeof window === "undefined" || !userId || !studyId) return;
  try {
    const key = `${RECENT_STUDIES_PREFIX}${userId}`;
    const raw = window.localStorage.getItem(key);
    const existing: RecentStudyRecord[] = raw ? (JSON.parse(raw) as RecentStudyRecord[]) : [];
    const next: RecentStudyRecord[] = [
      { studyId, lastTab, visitedAt: new Date().toISOString() },
      ...existing.filter((item) => item.studyId !== studyId),
    ].slice(0, MAX_RECENT_ITEMS);
    window.localStorage.setItem(key, JSON.stringify(next));
  } catch {
    // Ignore localStorage quota or private-mode errors
  }
}

export function getRecentStudies(
  userId: string,
  authorizedStudies: ApiStudy[],
  limit = 3,
): ResolvedRecentStudy[] {
  const byId = new Map(authorizedStudies.map((s) => [s.id, s]));
  const resolved: ResolvedRecentStudy[] = [];
  const seen = new Set<string>();

  if (typeof window !== "undefined" && userId) {
    try {
      const raw = window.localStorage.getItem(`${RECENT_STUDIES_PREFIX}${userId}`);
      if (raw) {
        const parsed = JSON.parse(raw) as RecentStudyRecord[];
        for (const rec of parsed) {
          const study = byId.get(rec.studyId);
          if (study && !seen.has(study.id)) {
            seen.add(study.id);
            resolved.push({
              study,
              lastTab: rec.lastTab === "reports" ? "reports" : "review",
              visitedAt: rec.visitedAt,
            });
          }
          if (resolved.length >= limit) break;
        }
      }
    } catch {
      // Ignore malformed storage
    }
  }

  return resolved;
}

export function formatRelativeVisit(iso: string | null): string {
  if (!iso) return "尚未访问";
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return "";
  const diffMin = Math.max(0, Math.floor((Date.now() - ts) / 60_000));
  if (diffMin < 1) return "刚刚访问";
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} 小时前`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay === 1) return "昨天";
  if (diffDay < 7) return `${diffDay} 天前`;
  return iso.slice(0, 10);
}
