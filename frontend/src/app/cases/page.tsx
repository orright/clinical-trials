"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import {
  CaseUploadDrawer,
  DeleteCaseConfirmModal,
} from "@/components/cases/case-queue-drawers";
import { CaseQueueTable, type QueueRowItem } from "@/components/cases/case-queue-table";
import {
  useQueueParseSync,
  type CaseParseProgress,
} from "@/components/cases/use-queue-parse-sync";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { UploadIcon } from "@/components/ui/icons";
import type { CaseWorkflowState } from "@/components/ui/status-badge";
import {
  createScreeningCaseApi,
  fetchStudyCasesApi,
  purgeScreeningCaseApi,
  uploadCaseDocumentApi,
  type ApiCaseSummary,
} from "@/lib/api-cases";
import {
  ApiError,
  fetchStudiesApi,
  getAuthSession,
  type ApiStudy,
} from "@/lib/api-client";
import {
  buildStudyHref,
  recordRecentStudy,
  resolveStudyPi,
  resolveStudyVersionLabel,
} from "@/lib/portal-context";

function mapApiCaseToRow(
  item: ApiCaseSummary,
  versionLabel: string,
  parseProgress?: CaseParseProgress,
): QueueRowItem {
  const wfMap: Record<ApiCaseSummary["workflow_status"], CaseWorkflowState> = {
    open: item.document_count > 0 ? "in_review" : "need_more_info",
    need_more_info: "need_more_info",
    finalized: "finalized",
    amended: "in_review",
    deleting: "need_more_info",
  };
  const isParsing = item.parsing_documents > 0;
  return {
    backendId: item.id,
    caseId: item.screening_id,
    siteId: item.site_id,
    siteLabel: item.site_code,
    runLabel: item.document_count > 0 ? `${item.document_count} 份资料` : "待上传材料",
    criteriaVersion: versionLabel,
    sex: item.derived_sex || (isParsing ? "解析中" : item.document_count > 0 ? "已解析" : "待上传"),
    ageLabel:
      item.derived_age_label ||
      (isParsing
        ? `解析中 (${item.parsing_documents})`
        : item.document_count > 0
          ? "待核人口学"
          : "待上传"),
    icfDate: item.icf_date ?? "-",
    screeningDate: item.screening_date,
    totalPages: item.total_pages,
    validPages: item.valid_pages,
    filteredNoisePages: item.filtered_pages,
    inclusionDone: item.active_run_id ? 4 : 0,
    inclusionTotal: 4,
    exclusionDone: item.active_run_id ? 15 : 0,
    exclusionTotal: 15,
    pendingReview: item.parsing_documents,
    workflowState: wfMap[item.workflow_status],
    updatedAt: item.updated_at.slice(0, 16).replace("T", " "),
    identityAlertLevel: item.identity_alert_level,
    parsingDocuments: item.parsing_documents,
    parseProgress,
  };
}

function CasesDashboardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlStudyId = searchParams.get("studyId") ?? "";

  const [loading, setLoading] = useState(true);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [unauthorizedStudy, setUnauthorizedStudy] = useState(false);
  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [activeStudyId, setActiveStudyId] = useState("");
  const [apiCases, setApiCases] = useState<ApiCaseSummary[]>([]);
  const [selectedSiteId, setSelectedSiteId] = useState("");
  const [siteFilter, setSiteFilter] = useState<string>("all");
  const [searchTerm, setSearchTerm] = useState("");
  const [onlyPending, setOnlyPending] = useState(false);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [newScreeningId, setNewScreeningId] = useState("");
  const [icfDate, setIcfDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [screeningDate, setScreeningDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadFeedback, setUploadFeedback] = useState<string | null>(null);

  const [pendingDelete, setPendingDelete] = useState<QueueRowItem | null>(null);
  const [deleteReason, setDeleteReason] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [queueNotice, setQueueNotice] = useState<string | null>(null);

  const loadLiveCases = useCallback(
    async (requestedStudyId: string) => {
      const session = getAuthSession();
      if (!session) {
        setStudies([]);
        setApiCases([]);
        setLoading(false);
        return;
      }
      setLoading(true);
      setLiveError(null);
      setUnauthorizedStudy(false);
      try {
        const list = await fetchStudiesApi();
        setStudies(list);

        if (requestedStudyId) {
          const matched = list.find((s) => s.id === requestedStudyId);
          if (!matched) {
            // Do NOT silently fall back to another study when explicit studyId is unauthorized
            setUnauthorizedStudy(true);
            setActiveStudyId("");
            setApiCases([]);
            return;
          }
          setActiveStudyId(matched.id);
          setSelectedSiteId((prev) =>
            matched.sites.some((s) => s.id === prev) ? prev : (matched.sites[0]?.id ?? ""),
          );
          recordRecentStudy(session.user.id, matched.id, "review");
          setApiCases(await fetchStudyCasesApi(matched.id));
          return;
        }

        const fallback = list[0] ?? null;
        if (!fallback) {
          setActiveStudyId("");
          setApiCases([]);
          return;
        }
        setActiveStudyId(fallback.id);
        setSelectedSiteId((prev) =>
          fallback.sites.some((s) => s.id === prev) ? prev : (fallback.sites[0]?.id ?? ""),
        );
        recordRecentStudy(session.user.id, fallback.id, "review");
        router.replace(buildStudyHref("/cases", fallback.id));
        setApiCases(await fetchStudyCasesApi(fallback.id));
      } catch (err) {
        setLiveError(
          err instanceof ApiError ? err.message : "无法读取后端案例列表，请确认后端 API 运行正常",
        );
      } finally {
        setLoading(false);
      }
    },
    [router],
  );

  useEffect(() => {
    void loadLiveCases(urlStudyId);
    const onAuth = () => void loadLiveCases(urlStudyId);
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
  }, [loadLiveCases, urlStudyId]);

  const handleSwitchStudy = (nextStudyId: string) => {
    if (!nextStudyId || nextStudyId === activeStudyId) return;
    setSiteFilter("all");
    setQueueNotice(null);
    router.replace(buildStudyHref("/cases", nextStudyId));
  };

  const refreshCasesSilent = useCallback(async () => {
    if (!activeStudyId || !getAuthSession()) return;
    try {
      setApiCases(await fetchStudyCasesApi(activeStudyId));
    } catch {
      // Keep current list on transient background refresh error
    }
  }, [activeStudyId]);

  const parsingCaseIds = apiCases.filter((c) => c.parsing_documents > 0).map((c) => c.id);
  const progressByCase = useQueueParseSync({
    parsingCaseIds,
    onRefreshSilent: refreshCasesSilent,
  });

  const activeStudy = studies.find((s) => s.id === activeStudyId) ?? null;
  const versionLabel = activeStudy ? resolveStudyVersionLabel(activeStudy) : "未发布标准";
  const activePi = activeStudy ? resolveStudyPi(activeStudy) : "";
  const allRows: QueueRowItem[] = apiCases.map((c) =>
    mapApiCaseToRow(c, versionLabel, progressByCase[c.id]),
  );

  const visibleCases = allRows.filter((item) => {
    if (siteFilter !== "all" && item.siteId && item.siteId !== siteFilter) return false;
    if (
      onlyPending &&
      item.workflowState !== "in_review" &&
      item.workflowState !== "need_more_info"
    ) {
      return false;
    }
    if (searchTerm.trim() && !item.caseId.toLowerCase().includes(searchTerm.trim().toLowerCase())) {
      return false;
    }
    return true;
  });

  const handleCreateCase = async () => {
    const trimmed = newScreeningId.trim().toUpperCase();
    if (!trimmed) {
      setUploadError("请填写受试者筛选号");
      return;
    }
    if (!/^[A-Z0-9][A-Z0-9_-]{2,31}$/.test(trimmed)) {
      setUploadError("筛选号仅允许大写字母、数字与连字符（如 S01-0001），严禁输入患者真实姓名");
      return;
    }
    if (!activeStudy) {
      setUploadError("当前租户尚未创建试验项目，请先前往「项目管理」新建试验与研究中心");
      return;
    }
    const siteId = selectedSiteId || activeStudy.sites[0]?.id;
    if (!siteId) {
      setUploadError("当前项目尚未配置研究中心，请先在「项目管理」添加研究中心");
      return;
    }
    setUploadError(null);
    setUploadFeedback(null);
    setSubmitting(true);
    try {
      setUploadProgress("正在创建受试者筛查档案…");
      const created = await createScreeningCaseApi(activeStudy.id, siteId, {
        screening_id: trimmed,
        screening_date: screeningDate,
        icf_date: icfDate || null,
      });

      const uploadedCount = selectedFiles.length;
      if (uploadedCount > 0) {
        for (let i = 0; i < uploadedCount; i += 1) {
          const file = selectedFiles[i];
          setUploadProgress(`正在校验并上传第 ${i + 1}/${uploadedCount} 份：${file.name}…`);
          await uploadCaseDocumentApi(created.id, file);
        }
      }

      setUploadOpen(false);
      setSelectedFiles([]);
      setNewScreeningId("");
      setUploadFeedback(null);
      setUploadError(null);
      setQueueNotice(
        uploadedCount > 0
          ? `已创建 ${trimmed} 并上传 ${uploadedCount} 份材料，条目中正实时显示解析进度`
          : `已创建 ${trimmed} 并加入受试者队列`,
      );
      await refreshCasesSilent();
    } catch (err) {
      setUploadError(err instanceof ApiError ? err.message : "建档或上传失败，请稍后重试");
    } finally {
      setSubmitting(false);
      setUploadProgress(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!pendingDelete?.backendId) return;
    const removedId = pendingDelete.caseId;
    setDeleting(true);
    try {
      const receipt = await purgeScreeningCaseApi(pendingDelete.backendId, deleteReason);
      await loadLiveCases(activeStudyId);
      setQueueNotice(
        `已完成 ${removedId} 两阶段彻底删除（清零 COS ${receipt.purged_storage_objects} 个文件，已记录审计回执）`,
      );
      setPendingDelete(null);
      setDeleteReason("");
    } catch (err) {
      setQueueNotice(err instanceof ApiError ? `删除失败：${err.message}` : "删除失败");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <AppShell
      fullHeight
      studyContext={{
        studies,
        activeStudyId,
        onSelectStudy: handleSwitchStudy,
        portalTab: "review",
      }}
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2 whitespace-nowrap">
            <span className="hidden truncate text-[14px] font-bold text-[var(--ink-primary)] xl:inline">
              数据审核
            </span>
            <span className="font-mono-num hidden rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-2 py-0.5 text-[11.5px] font-semibold text-[var(--brand)] sm:inline">
              {versionLabel}
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Link
              href={buildStudyHref("/studies", activeStudyId)}
              className="hidden h-8 items-center whitespace-nowrap rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-[12px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)] lg:inline-flex"
            >
              项目标准
            </Link>
            <Button
              variant="primary"
              size="sm"
              disabled={!activeStudy}
              onClick={() => {
                setUploadOpen((prev) => !prev);
                setUploadFeedback(null);
                setUploadError(null);
              }}
            >
              <UploadIcon />
              <span className="hidden sm:inline">新建受试者与上传</span>
              <span className="sm:hidden">新建上传</span>
            </Button>
          </div>
        </>
      }
    >
      {unauthorizedStudy ? (
        <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
          <div className="text-[15px] font-bold text-[var(--ink-primary)]">
            无权访问指定试验项目或项目不存在
          </div>
          <p className="max-w-md text-[12.5px] text-[var(--ink-secondary)]">
            为防止多项目跨单误操作，系统不会静默切换至其他项目。请返回项目 Portal 选择已授权的试验项目。
          </p>
          <Link href="/portal?tab=review">
            <Button variant="primary" size="sm">
              ← 返回项目 Portal
            </Button>
          </Link>
        </div>
      ) : (
        <div className="flex h-full flex-col overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2 text-[12px] text-[var(--ink-secondary)] md:px-5">
            <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1">
              <label className="inline-flex items-center gap-1">
                <span className="text-[var(--ink-muted)]">中心：</span>
                <select
                  value={siteFilter}
                  onChange={(e) => setSiteFilter(e.target.value)}
                  className="cursor-pointer rounded bg-transparent font-medium text-[var(--ink-primary)] outline-none hover:text-[var(--brand)]"
                >
                  <option value="all">全部授权中心</option>
                  {(activeStudy?.sites ?? []).map((s) => (
                    <option key={s.id} value={s.id}>
                      [{s.code}] {s.name}
                    </option>
                  ))}
                </select>
              </label>
              {activeStudy?.sponsor_name && (
                <span className="hidden truncate md:inline">
                  <span className="text-[var(--ink-muted)]">申办方：</span>
                  <span className="font-medium text-[var(--ink-primary)]">
                    {activeStudy.sponsor_name}
                  </span>
                </span>
              )}
              {activePi && (
                <span className="hidden truncate lg:inline">
                  <span className="text-[var(--ink-muted)]">PI：</span>
                  <span className="font-medium text-[var(--ink-primary)]">{activePi}</span>
                </span>
              )}
            </div>
            <span className="font-mono-num hidden text-[11.5px] text-[var(--ink-muted)] md:inline">
              GCP 四级隔离 · 脱敏归档
            </span>
          </div>

          <div className="flex min-h-0 flex-1 overflow-hidden">
            <div className="flex min-w-0 flex-1 flex-col overflow-y-auto px-3 py-3 md:px-5 md:py-4">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex items-center gap-2">
                  <h1 className="text-[15px] font-bold text-[var(--ink-primary)] sm:text-[16px]">
                    受试者
                  </h1>
                  <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--bg-surface)] px-2 py-0.5 text-[12px] text-[var(--ink-muted)]">
                    共 {allRows.length} 例
                  </span>
                </div>

                <div className="flex w-full flex-wrap items-center gap-2.5 text-[12px] text-[var(--ink-secondary)] sm:w-auto sm:gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                    <input
                      type="checkbox"
                      checked={onlyPending}
                      onChange={(e) => setOnlyPending(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-[var(--border-strong)] accent-[var(--brand)]"
                    />
                    <span>仅看待复核 / 待补材</span>
                  </label>

                  <Link
                    href={buildStudyHref("/reports", activeStudyId)}
                    className="hidden hover:text-[var(--brand)] sm:inline"
                  >
                    审核报表
                  </Link>

                  <input
                    type="search"
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    placeholder="搜索受试者编号"
                    className="h-8 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)] outline-none placeholder:text-[var(--ink-muted)] focus:border-[var(--brand)] sm:w-44"
                  />
                </div>
              </div>

              {liveError && (
                <div className="mt-3 flex items-center justify-between rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-3.5 py-2 text-[12px] font-semibold text-[var(--fail-ink)]">
                  <span>{liveError}</span>
                  <button
                    type="button"
                    onClick={() => void loadLiveCases(activeStudyId)}
                    className="cursor-pointer underline"
                  >
                    重新加载
                  </button>
                </div>
              )}

              {queueNotice && (
                <div className="mt-3 flex items-center justify-between rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] px-3.5 py-2 text-[12px] text-[var(--ink-secondary)]">
                  <span>{queueNotice}</span>
                  <button
                    type="button"
                    onClick={() => setQueueNotice(null)}
                    className="cursor-pointer font-semibold text-[var(--brand)] hover:underline"
                  >
                    知道了
                  </button>
                </div>
              )}

              <CaseQueueTable
                visibleCases={visibleCases}
                totalCount={allRows.length}
                liveMode
                loading={loading}
                onRequestDelete={(item) => {
                  setPendingDelete(item);
                  setDeleteReason("");
                }}
              />
            </div>

            <CaseUploadDrawer
              open={uploadOpen}
              onClose={() => setUploadOpen(false)}
              liveMode
              sites={activeStudy?.sites ?? []}
              selectedSiteId={selectedSiteId}
              onSiteChange={setSelectedSiteId}
              screeningId={newScreeningId}
              onScreeningIdChange={(v) => {
                setNewScreeningId(v);
                if (uploadError) setUploadError(null);
              }}
              icfDate={icfDate}
              onIcfDateChange={setIcfDate}
              screeningDate={screeningDate}
              onScreeningDateChange={setScreeningDate}
              selectedFiles={selectedFiles}
              onFilesChange={setSelectedFiles}
              submitting={submitting}
              uploadProgress={uploadProgress}
              error={uploadError}
              feedback={uploadFeedback}
              onSubmit={() => void handleCreateCase()}
            />
          </div>
        </div>
      )}

      {pendingDelete && (
        <DeleteCaseConfirmModal
          caseId={pendingDelete.caseId}
          subtitle={pendingDelete.runLabel}
          workflowState={pendingDelete.workflowState}
          liveMode
          reason={deleteReason}
          onReasonChange={setDeleteReason}
          deleting={deleting}
          onCancel={() => {
            setPendingDelete(null);
            setDeleteReason("");
          }}
          onConfirm={() => void handleConfirmDelete()}
        />
      )}
    </AppShell>
  );
}

export default function CasesDashboardPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-screen items-center justify-center bg-[var(--bg-canvas)] text-[13px] text-[var(--ink-muted)]">
          正在加载受试者队列…
        </div>
      }
    >
      <CasesDashboardInner />
    </Suspense>
  );
}
