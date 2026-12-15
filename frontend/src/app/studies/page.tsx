"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { AdminOnlyNotice } from "@/components/shell/admin-only-notice";
import { AppShell } from "@/components/shell/app-shell";
import { StudyCriteriaPanel } from "@/components/studies/study-criteria-panel";
import { StudyDeleteModal } from "@/components/studies/study-delete-modal";
import {
  StudyCreateCard,
  StudyProfileCard,
  type StudyProjectTab,
} from "@/components/studies/study-profile-cards";
import {
  StudyMembershipsPanel,
  StudySitesPanel,
} from "@/components/studies/study-sites-members-panel";
import { Button } from "@/components/ui/button";
import {
  deleteStudyApi,
  fetchStudyMembershipsApi,
  fetchTenantUsersApi,
  type ApiStudyMembership,
  type ApiTenantUser,
} from "@/lib/api-admin";
import {
  ApiError,
  fetchCriteriaVersionsApi,
  fetchStudiesApi,
  getAuthSession,
  type ApiCriteriaVersion,
  type ApiStudy,
} from "@/lib/api-client";
import { buildStudyHref } from "@/lib/portal-context";

function StudiesManagementInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlStudyId = searchParams.get("studyId") ?? "";
  const urlCreateFlag = searchParams.get("create") === "1";

  const [loading, setLoading] = useState(true);
  const [isTenantAdmin, setIsTenantAdmin] = useState(false);
  const [unauthorizedStudy, setUnauthorizedStudy] = useState(false);

  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [selectedStudyId, setSelectedStudyId] = useState("");
  const [activeTab, setActiveTab] = useState<StudyProjectTab>("criteria");

  const [versions, setVersions] = useState<ApiCriteriaVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [memberships, setMemberships] = useState<ApiStudyMembership[]>([]);
  const [tenantUsers, setTenantUsers] = useState<ApiTenantUser[]>([]);
  const [canManageStudy, setCanManageStudy] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletingStudy, setDeletingStudy] = useState(false);

  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadStudyDetails = useCallback(async (studyId: string) => {
    const vList = await fetchCriteriaVersionsApi(studyId);
    setVersions(vList);
    setSelectedVersionId((prev) =>
      prev && vList.some((v) => v.id === prev) ? prev : (vList[0]?.id ?? null),
    );
    try {
      const [mList, uList] = await Promise.all([
        fetchStudyMembershipsApi(studyId),
        fetchTenantUsersApi().catch(() => [] as ApiTenantUser[]),
      ]);
      setMemberships(mList);
      setTenantUsers(uList);
      setCanManageStudy(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setMemberships([]);
        setCanManageStudy(false);
      } else {
        throw err;
      }
    }
  }, []);

  const loadStudies = useCallback(
    async (preferredId?: string) => {
      const session = getAuthSession();
      if (!session) {
        setLoading(false);
        return;
      }
      setIsTenantAdmin(session.user.is_tenant_admin);
      if (!session.user.is_tenant_admin) {
        setStudies([]);
        setSelectedStudyId("");
        setVersions([]);
        setMemberships([]);
        setTenantUsers([]);
        setCanManageStudy(false);
        setUnauthorizedStudy(false);
        setLoading(false);
        return;
      }
      if (urlCreateFlag && session.user.is_tenant_admin) {
        setCreateOpen(true);
      }
      setUnauthorizedStudy(false);
      try {
        const list = await fetchStudiesApi();
        setStudies(list);

        const requested = preferredId !== undefined ? preferredId : urlStudyId;
        if (requested) {
          if (!list.some((s) => s.id === requested)) {
            setUnauthorizedStudy(true);
            setSelectedStudyId("");
            setVersions([]);
            setMemberships([]);
            return;
          }
          setSelectedStudyId(requested);
          await loadStudyDetails(requested);
          return;
        }

        const targetId = list[0]?.id ?? "";
        setSelectedStudyId(targetId);
        if (targetId) {
          await loadStudyDetails(targetId);
        }
      } catch (err) {
        setErrorMsg(err instanceof ApiError ? err.message : "加载试验项目失败");
      } finally {
        setLoading(false);
      }
    },
    [loadStudyDetails, urlCreateFlag, urlStudyId],
  );

  useEffect(() => {
    void loadStudies(urlStudyId);
    const onAuth = () => void loadStudies(urlStudyId);
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
  }, [loadStudies, urlStudyId]);

  const activeStudy = studies.find((s) => s.id === selectedStudyId) ?? null;

  const handleSelectStudyById = (studyId: string) => {
    if (!studyId || studyId === selectedStudyId) return;
    setNotice(null);
    setErrorMsg(null);
    router.replace(buildStudyHref("/studies", studyId));
  };

  const handleDeleteStudy = async () => {
    if (!activeStudy) return;
    setDeletingStudy(true);
    setErrorMsg(null);
    try {
      const receipt = await deleteStudyApi(activeStudy.id);
      setDeleteOpen(false);
      setSelectedStudyId("");
      setVersions([]);
      setMemberships([]);
      router.replace("/studies");
      await loadStudies("");
      setNotice(
        `已永久删除试验项目 [${receipt.code}]（同步清理受试者案例 ${receipt.deleted_cases} 例、存储对象 ${receipt.purged_storage_objects} 个）`,
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "删除试验项目失败");
    } finally {
      setDeletingStudy(false);
    }
  };

  return (
    <AppShell
      fullHeight
      studyContext={
        isTenantAdmin
          ? {
              studies,
              activeStudyId: selectedStudyId,
              onSelectStudy: handleSelectStudyById,
              portalTab: "review",
            }
          : undefined
      }
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2 whitespace-nowrap">
            <h1 className="hidden truncate text-[13.5px] font-semibold text-[var(--ink-secondary)] xl:inline">
              项目与标准配置
            </h1>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {isTenantAdmin && (
              <Button variant="primary" size="sm" onClick={() => setCreateOpen((v) => !v)}>
                {createOpen ? (
                  "取消新建"
                ) : (
                  <>
                    <span className="hidden sm:inline">+ 新建试验项目</span>
                    <span className="sm:hidden">+ 新建项目</span>
                  </>
                )}
              </Button>
            )}
          </div>
        </>
      }
    >
      {loading ? (
        <div className="flex h-full items-center justify-center text-[13px] text-[var(--ink-muted)]">
          正在加载试验项目列表…
        </div>
      ) : !isTenantAdmin ? (
        <AdminOnlyNotice moduleName="项目与标准配置" />
      ) : unauthorizedStudy ? (
        <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
          <div className="text-[15px] font-bold text-[var(--ink-primary)]">
            无权访问指定试验项目或项目不存在
          </div>
          <p className="max-w-md text-[12.5px] text-[var(--ink-secondary)]">
            请返回项目 Portal 或查看已授权的项目目录。
          </p>
          <div className="flex items-center gap-2">
            <Link href="/portal">
              <Button variant="primary" size="sm">
                ← 返回项目 Portal
              </Button>
            </Link>
            <Link href="/studies">
              <Button variant="secondary" size="sm">
                查看全部授权项目
              </Button>
            </Link>
          </div>
        </div>
      ) : (
        <div className="grid h-full grid-cols-1 overflow-y-auto lg:grid-cols-[288px_1fr] lg:overflow-hidden">
          {/* Left Study Directory Sidebar */}
          <aside className="flex max-h-[210px] flex-col gap-1 overflow-y-auto border-b border-[var(--border)] bg-[var(--bg-surface)] p-3 lg:max-h-none lg:border-r lg:border-b-0 lg:p-3.5">
            <div className="px-2 pb-1.5 text-[12px] font-semibold text-[var(--ink-muted)]">
              授权试验项目 ({studies.length})
            </div>
            {studies.map((s) => {
              const active = s.id === selectedStudyId;
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => handleSelectStudyById(s.id)}
                  className={`cursor-pointer rounded-[var(--radius-md)] px-3 py-2.5 text-left transition-colors ${
                    active
                      ? "bg-[var(--bg-selected)] shadow-[inset_3px_0_0_var(--brand)]"
                      : "hover:bg-[var(--bg-toolbar)]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-num text-[13px] font-bold text-[var(--ink-primary)]">
                      {s.code}
                    </span>
                    <span className="font-mono-num rounded bg-[var(--bg-toolbar)] px-1.5 py-0.5 text-[10.5px] font-semibold text-[var(--ink-secondary)]">
                      {s.active_protocol_version ?? s.active_version_label ?? "未发布"}
                    </span>
                  </div>
                  <div className="mt-1 line-clamp-2 text-[12px] text-[var(--ink-secondary)]">
                    {s.name}
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                    <span>{s.sites.length} 个参研中心</span>
                    <span className="truncate pl-2">{s.sponsor_name || "待维护申办方"}</span>
                  </div>
                </button>
              );
            })}
          </aside>

          {/* Right Main Study Management Workspace */}
          <section className="overflow-y-auto bg-[var(--bg-canvas)] p-3.5 md:p-6">
            <div className="mx-auto max-w-[1040px] space-y-5">
              {(notice || errorMsg) && (
                <div
                  className={`flex items-center justify-between rounded-[var(--radius-md)] px-4 py-2.5 text-[12.5px] font-semibold ${
                    errorMsg
                      ? "bg-[var(--fail-bg)] text-[var(--fail-ink)]"
                      : "bg-[var(--pass-bg)] text-[var(--pass-ink)]"
                  }`}
                >
                  <span>{errorMsg || notice}</span>
                  <button
                    type="button"
                    onClick={() => {
                      setNotice(null);
                      setErrorMsg(null);
                    }}
                    className="cursor-pointer underline"
                  >
                    关闭
                  </button>
                </div>
              )}

              {createOpen && (
                <StudyCreateCard
                  onCreated={async (created) => {
                    setCreateOpen(false);
                    setErrorMsg(null);
                    router.replace(buildStudyHref("/studies", created.id));
                    await loadStudies(created.id);
                    setNotice(`已创建试验项目 [${created.code}]，请接着配置研究中心与入排标准`);
                  }}
                  onError={(m) => {
                    setNotice(null);
                    setErrorMsg(m);
                  }}
                />
              )}

              {activeStudy && (
                <>
                  <StudyProfileCard
                    key={activeStudy.id}
                    study={activeStudy}
                    versionsCount={versions.length}
                    membershipsCount={memberships.length}
                    activeTab={activeTab}
                    canManageStudy={canManageStudy}
                    isTenantAdmin={isTenantAdmin}
                    onSelectTab={setActiveTab}
                    onSaved={async () => {
                      await loadStudies(activeStudy.id);
                      setErrorMsg(null);
                      setNotice("已更新项目配置并写入审计日志");
                    }}
                    onRequestDelete={() => setDeleteOpen(true)}
                    onError={(m) => {
                      setNotice(null);
                      setErrorMsg(m);
                    }}
                  />

                  <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
                    {activeTab === "criteria" && (
                      <StudyCriteriaPanel
                        study={activeStudy}
                        versions={versions}
                        selectedVersionId={selectedVersionId}
                        canManage={canManageStudy}
                        onSelectVersion={setSelectedVersionId}
                        onReload={() => loadStudies(activeStudy.id)}
                        onNotice={(m) => {
                          setErrorMsg(null);
                          setNotice(m);
                        }}
                        onError={(m) => {
                          setNotice(null);
                          setErrorMsg(m);
                        }}
                      />
                    )}
                    {activeTab === "sites" && (
                      <StudySitesPanel
                        study={activeStudy}
                        onChanged={() => loadStudies(activeStudy.id)}
                        onNotice={(m) => {
                          setErrorMsg(null);
                          setNotice(m);
                        }}
                        onError={(m) => {
                          setNotice(null);
                          setErrorMsg(m);
                        }}
                      />
                    )}
                    {activeTab === "members" && (
                      <StudyMembershipsPanel
                        study={activeStudy}
                        memberships={memberships}
                        tenantUsers={tenantUsers}
                        canManage={canManageStudy}
                        onChanged={() => loadStudyDetails(activeStudy.id)}
                        onNotice={(m) => {
                          setErrorMsg(null);
                          setNotice(m);
                        }}
                        onError={(m) => {
                          setNotice(null);
                          setErrorMsg(m);
                        }}
                      />
                    )}
                  </div>
                </>
              )}
            </div>
          </section>
        </div>
      )}
      {deleteOpen && activeStudy && (
        <StudyDeleteModal
          study={activeStudy}
          deleting={deletingStudy}
          onCancel={() => setDeleteOpen(false)}
          onConfirm={handleDeleteStudy}
        />
      )}
    </AppShell>
  );
}

export default function StudiesManagementPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-screen items-center justify-center bg-[var(--bg-canvas)] text-[13px] text-[var(--ink-muted)]">
          正在加载试验项目管理…
        </div>
      }
    >
      <StudiesManagementInner />
    </Suspense>
  );
}
