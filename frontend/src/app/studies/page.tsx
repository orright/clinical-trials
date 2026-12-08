"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { StudyCriteriaPanel } from "@/components/studies/study-criteria-panel";
import { StudyDeleteModal } from "@/components/studies/study-delete-modal";
import {
  StudyMembershipsPanel,
  StudySitesPanel,
} from "@/components/studies/study-sites-members-panel";
import { Button } from "@/components/ui/button";
import {
  createStudyApi,
  deleteStudyApi,
  fetchOrgUsersApi,
  fetchStudyMembershipsApi,
  updateStudyApi,
  type ApiOrgUser,
  type ApiStudyMembership,
} from "@/lib/api-admin";
import {
  ApiError,
  fetchCriteriaVersionsApi,
  fetchStudiesApi,
  getAuthSession,
  type ApiCriteriaVersion,
  type ApiStudy,
} from "@/lib/api-client";

type ProjectTab = "criteria" | "sites" | "members";

export default function StudiesManagementPage() {
  const [loading, setLoading] = useState(true);
  const [isOrgAdmin, setIsOrgAdmin] = useState(false);

  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [selectedStudyId, setSelectedStudyId] = useState("");
  const [activeTab, setActiveTab] = useState<ProjectTab>("criteria");

  const [versions, setVersions] = useState<ApiCriteriaVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [memberships, setMemberships] = useState<ApiStudyMembership[]>([]);
  const [orgUsers, setOrgUsers] = useState<ApiOrgUser[]>([]);
  const [canManageStudy, setCanManageStudy] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deletingStudy, setDeletingStudy] = useState(false);
  const [newCode, setNewCode] = useState("");
  const [newName, setNewName] = useState("");
  const [newStrictPii, setNewStrictPii] = useState(true);

  const [editingStudy, setEditingStudy] = useState(false);
  const [editName, setEditName] = useState("");
  const [editStrictPii, setEditStrictPii] = useState(true);
  const [saving, setSaving] = useState(false);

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
        fetchOrgUsersApi().catch(() => [] as ApiOrgUser[]),
      ]);
      setMemberships(mList);
      setOrgUsers(uList);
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
      setIsOrgAdmin(session.user.is_org_admin);
      try {
        const list = await fetchStudiesApi();
        setStudies(list);
        const targetId =
          preferredId && list.some((s) => s.id === preferredId)
            ? preferredId
            : selectedStudyId && list.some((s) => s.id === selectedStudyId)
              ? selectedStudyId
              : (list[0]?.id ?? "");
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
    [loadStudyDetails, selectedStudyId],
  );

  useEffect(() => {
    void loadStudies();
    const onAuth = () => void loadStudies();
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeStudy = studies.find((s) => s.id === selectedStudyId) ?? null;

  const handleSelectStudy = (study: ApiStudy) => {
    setSelectedStudyId(study.id);
    setEditingStudy(false);
    setNotice(null);
    setErrorMsg(null);
    void loadStudyDetails(study.id);
  };

  const handleCreateStudy = async () => {
    if (!newCode.trim() || !newName.trim()) {
      setErrorMsg("请填写试验方案编号与项目名称");
      return;
    }
    setSaving(true);
    setErrorMsg(null);
    try {
      const created = await createStudyApi({
        code: newCode.trim(),
        name: newName.trim(),
        strict_pii_redaction: newStrictPii,
      });
      setCreateOpen(false);
      setNewCode("");
      setNewName("");
      setNewStrictPii(true);
      await loadStudies(created.id);
      setNotice(`已创建试验项目 [${created.code}]，请接着配置研究中心与入排标准`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "创建试验项目失败");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveStudy = async () => {
    if (!activeStudy || !editName.trim()) return;
    setSaving(true);
    setErrorMsg(null);
    try {
      await updateStudyApi(activeStudy.id, {
        name: editName.trim(),
        strict_pii_redaction: editStrictPii,
      });
      setEditingStudy(false);
      await loadStudies(activeStudy.id);
      setNotice("已更新项目配置并写入审计日志");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "更新项目配置失败");
    } finally {
      setSaving(false);
    }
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
      await loadStudies();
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
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2 whitespace-nowrap">
            <h1 className="truncate text-[14px] font-bold text-[var(--ink-primary)] sm:text-[15px]">
              试验项目管理
            </h1>
            {activeStudy && (
              <>
                <span className="hidden text-[var(--border-strong)] sm:inline">/</span>
                <span className="font-mono-num hidden text-[13px] font-semibold text-[var(--ink-secondary)] sm:inline">
                  {activeStudy.code}
                </span>
              </>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link href="/org" className="hidden sm:inline-block">
              <Button variant="secondary" size="sm">
                机构与成员管理
              </Button>
            </Link>
            {isOrgAdmin && (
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
                  onClick={() => handleSelectStudy(s)}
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
                      {s.active_version_label ?? "未发布"}
                    </span>
                  </div>
                  <div className="mt-1 line-clamp-2 text-[12px] text-[var(--ink-secondary)]">
                    {s.name}
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
                    <span>{s.sites.length} 个参研中心</span>
                    <span>{s.strict_pii_redaction ? "严格脱敏" : "标准模式"}</span>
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
                <div className="rounded-[var(--radius-lg)] border border-[var(--brand)]/35 bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-card)]">
                  <h2 className="text-[14px] font-bold text-[var(--ink-primary)]">
                    新建临床试验项目
                  </h2>
                  <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <label className="text-[12px]">
                      <span className="text-[var(--ink-secondary)]">方案编号 *</span>
                      <input
                        type="text"
                        value={newCode}
                        onChange={(e) => setNewCode(e.target.value)}
                        placeholder="如 CT-2026-ONC-09"
                        className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
                      />
                    </label>
                    <label className="text-[12px] sm:col-span-2">
                      <span className="text-[var(--ink-secondary)]">试验项目全称 *</span>
                      <input
                        type="text"
                        value={newName}
                        onChange={(e) => setNewName(e.target.value)}
                        placeholder="输入方案名称"
                        className="mt-1 h-9 w-full rounded border border-[var(--border-strong)] px-3"
                      />
                    </label>
                  </div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                    <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px]">
                      <input
                        type="checkbox"
                        checked={newStrictPii}
                        onChange={(e) => setNewStrictPii(e.target.checked)}
                      />
                      <span>强制开启 PII 脱敏网关（送入大模型前严格替换姓名/住院号/身份证）</span>
                    </label>
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={saving}
                      onClick={() => void handleCreateStudy()}
                    >
                      {saving ? "创建中…" : "确认创建项目"}
                    </Button>
                  </div>
                </div>
              )}

              {activeStudy && (
                <>
                  {/* Study Profile Header Card */}
                  <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-card)]">
                    {editingStudy ? (
                      <div className="space-y-3">
                        <div className="flex flex-wrap items-center gap-3">
                          <span className="font-mono-num font-bold text-[var(--brand)]">
                            {activeStudy.code}
                          </span>
                          <input
                            type="text"
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            className="h-8 min-w-0 w-full flex-1 rounded border border-[var(--border-strong)] px-2.5 text-[13.5px] sm:min-w-[300px]"
                          />
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <label className="inline-flex cursor-pointer items-center gap-2 text-[12.5px]">
                            <input
                              type="checkbox"
                              checked={editStrictPii}
                              onChange={(e) => setEditStrictPii(e.target.checked)}
                            />
                            <span>强制开启 PII 脱敏网关</span>
                          </label>
                          <div className="flex gap-2">
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => setEditingStudy(false)}
                            >
                              取消
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={saving}
                              onClick={() => void handleSaveStudy()}
                            >
                              保存配置
                            </Button>
                          </div>
                        </div>
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-start justify-between gap-4">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono-num rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[12px] font-bold text-[var(--brand)]">
                              {activeStudy.code}
                            </span>
                            <span className="rounded bg-[var(--pass-bg)] px-2 py-0.5 text-[11px] font-semibold text-[var(--pass-ink)]">
                              {activeStudy.strict_pii_redaction ? "PII 脱敏网关已启用" : "脱敏策略：宽松"}
                            </span>
                            <span className="font-mono-num text-[12px] text-[var(--ink-muted)]">
                              当前锁定标准：{activeStudy.active_version_label ?? "尚未发布"}
                            </span>
                          </div>
                          <h2 className="mt-1.5 text-[17px] font-bold text-[var(--ink-primary)]">
                            {activeStudy.name}
                          </h2>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          {canManageStudy && (
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => {
                                setEditName(activeStudy.name);
                                setEditStrictPii(activeStudy.strict_pii_redaction);
                                setEditingStudy(true);
                              }}
                            >
                              编辑配置
                            </Button>
                          )}
                          {isOrgAdmin && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setDeleteOpen(true)}
                              className="text-[var(--fail-ink)] hover:bg-[var(--fail-bg)] hover:text-[var(--fail-ink)]"
                            >
                              删除项目
                            </Button>
                          )}
                          <Link href="/cases">
                            <Button variant="primary" size="sm">
                              进入筛查 →
                            </Button>
                          </Link>
                        </div>
                      </div>
                    )}

                    {/* Tabs */}
                    <div className="mt-4 flex gap-4 overflow-x-auto whitespace-nowrap border-t border-[var(--border-subtle)] pt-3 text-[12.5px] sm:gap-5 sm:text-[13px]">
                      {(
                        [
                          ["criteria", `入排标准版本 (${versions.length})`],
                          ["sites", `研究中心管理 (${activeStudy.sites.length})`],
                          ["members", `成员与原件权限 (${memberships.length})`],
                        ] as const
                      ).map(([tabId, label]) => (
                        <button
                          key={tabId}
                          type="button"
                          onClick={() => setActiveTab(tabId)}
                          className={`cursor-pointer border-b-2 pb-1.5 font-semibold transition-colors ${
                            activeTab === tabId
                              ? "border-[var(--brand)] text-[var(--brand)]"
                              : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                          }`}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Active Tab Content */}
                  <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-card)]">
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
                        orgUsers={orgUsers}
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
