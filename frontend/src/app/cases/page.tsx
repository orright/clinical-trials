"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  CaseUploadDrawer,
  DeleteCaseConfirmModal,
} from "@/components/cases/case-queue-drawers";
import { CaseQueueTable, type QueueRowItem } from "@/components/cases/case-queue-table";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { UploadIcon } from "@/components/ui/icons";
import type { CaseWorkflowState } from "@/components/ui/status-badge";
import {
  createScreeningCaseApi,
  fetchStudyCasesApi,
  purgeScreeningCaseApi,
  subscribeCaseEvents,
  uploadCaseDocumentApi,
  type ApiCaseSummary,
} from "@/lib/api-cases";
import {
  ApiError,
  fetchStudiesApi,
  getAuthSession,
  type ApiStudy,
} from "@/lib/api-client";
import { getResolvedCases, useWorkspaceState } from "@/lib/clinical-store";
import { ACTIVE_STUDY, type ScreeningCaseSummary } from "@/lib/mock-clinical-data";

function mapApiCaseToRow(item: ApiCaseSummary, versionLabel: string): QueueRowItem {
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
  };
}

export default function CasesDashboardPage() {
  const { state, addScreeningCase, deleteScreeningCase } = useWorkspaceState();
  const demoCases = getResolvedCases(state);

  const [authMode, setAuthMode] = useState<"checking" | "live" | "demo">("checking");
  const [liveError, setLiveError] = useState<string | null>(null);
  const [activeStudy, setActiveStudy] = useState<ApiStudy | null>(null);
  const [apiCases, setApiCases] = useState<ApiCaseSummary[]>([]);
  const [selectedSiteId, setSelectedSiteId] = useState("");
  const [siteFilter, setSiteFilter] = useState<string>("all");
  const [searchTerm, setSearchTerm] = useState("");
  const [onlyPending, setOnlyPending] = useState(false);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [newScreeningId, setNewScreeningId] = useState("S02-0150");
  const [icfDate, setIcfDate] = useState("2026-07-15");
  const [screeningDate, setScreeningDate] = useState("2026-07-15");
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadFeedback, setUploadFeedback] = useState<string | null>(null);

  const [pendingDelete, setPendingDelete] = useState<QueueRowItem | null>(null);
  const [deleteReason, setDeleteReason] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [queueNotice, setQueueNotice] = useState<string | null>(null);

  const liveMode = authMode === "live";

  const loadLiveCases = useCallback(async () => {
    const session = getAuthSession();
    if (!session) {
      setAuthMode("demo");
      setLiveError(null);
      return;
    }
    setAuthMode("live");
    setLiveError(null);
    try {
      const studies = await fetchStudiesApi();
      const first = studies[0] ?? null;
      if (!first) {
        setActiveStudy(null);
        setApiCases([]);
        return;
      }
      setActiveStudy(first);
      setSelectedSiteId((prev) => prev || first.sites[0]?.id || "");
      const rows = await fetchStudyCasesApi(first.id);
      setApiCases(rows);
    } catch (err) {
      setLiveError(
        err instanceof ApiError ? err.message : "无法读取后端案例列表，请确认后端 API 运行正常",
      );
    }
  }, []);

  useEffect(() => {
    void loadLiveCases();
    const onAuth = () => void loadLiveCases();
    window.addEventListener("cra-auth-changed", onAuth);
    return () => window.removeEventListener("cra-auth-changed", onAuth);
  }, [loadLiveCases]);

  const versionLabel = activeStudy?.active_version_label ?? ACTIVE_STUDY.version;
  const allRows: QueueRowItem[] =
    authMode === "checking"
      ? []
      : liveMode
        ? apiCases.map((c) => mapApiCaseToRow(c, versionLabel))
        : demoCases.map((c) => {
            const [incDone = 0, incTotal = 4] = c.inclusionPassed
              .split("/")
              .map((n) => Number(n) || 0);
            return {
              caseId: c.caseId,
              siteLabel: c.siteCode,
              runLabel: c.runLabel,
              criteriaVersion: c.criteriaVersion,
              sex: c.sex,
              ageLabel: c.ageLabel,
              icfDate: c.icfDate,
              screeningDate: c.screeningDate,
              totalPages: c.totalPages,
              validPages: c.validPages,
              filteredNoisePages: c.filteredNoisePages,
              inclusionDone: incDone,
              inclusionTotal: incTotal || 4,
              exclusionDone: c.exclusionCleared,
              exclusionTotal: 15,
              pendingReview: c.pendingReview,
              workflowState: c.workflowState,
              updatedAt: c.updatedAt,
            };
          });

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
      setUploadError("筛选号仅允许大写字母、数字与连字符（如 S02-0150），严禁输入患者真实姓名");
      return;
    }
    setUploadError(null);
    setUploadFeedback(null);

    if (liveMode && activeStudy) {
      const siteId = selectedSiteId || activeStudy.sites[0]?.id;
      if (!siteId) {
        setUploadError("当前账号未分配可建档的研究中心");
        return;
      }
      setSubmitting(true);
      try {
        setUploadProgress("正在创建受试者筛查档案…");
        const created = await createScreeningCaseApi(activeStudy.id, siteId, {
          screening_id: trimmed,
          screening_date: screeningDate,
          icf_date: icfDate || null,
        });

        let stopSse: (() => void) | null = null;
        if (selectedFiles.length > 0) {
          stopSse = subscribeCaseEvents(created.id, (ev) => {
            if (ev.event === "document_progress") {
              setUploadProgress(`正在解析并脱敏（${Number(ev.data.progress ?? 0)}%）…`);
            } else if (ev.event === "document_parsed") {
              setUploadProgress("解析、废页过滤与 PII 脱敏完成");
              void loadLiveCases();
            }
          });
          for (let i = 0; i < selectedFiles.length; i += 1) {
            const file = selectedFiles[i];
            setUploadProgress(
              `正在校验并上传第 ${i + 1}/${selectedFiles.length} 份：${file.name}…`,
            );
            await uploadCaseDocumentApi(created.id, file);
          }
        }
        await loadLiveCases();
        setSelectedFiles([]);
        setUploadFeedback(
          selectedFiles.length > 0
            ? `已创建 ${trimmed} 并提交 ${selectedFiles.length} 份资料进入解析脱敏流水线`
            : `已创建 ${trimmed} 并写入后端数据库与审计日志`,
        );
        if (stopSse) setTimeout(stopSse, 8000);
      } catch (err) {
        setUploadError(err instanceof ApiError ? err.message : "建档或上传失败，请稍后重试");
      } finally {
        setSubmitting(false);
        setUploadProgress(null);
      }
      return;
    }

    if (allRows.some((c) => c.caseId === trimmed)) {
      setUploadError(`筛选号 ${trimmed} 已在本中心建档`);
      return;
    }
    const created: ScreeningCaseSummary = {
      caseId: trimmed,
      studyCode: ACTIVE_STUDY.code,
      studyName: ACTIVE_STUDY.name,
      siteCode: "Site 02",
      siteName: "华东儿童医学中心",
      sex: "待解析",
      ageLabel: "待上传",
      icfDate,
      screeningDate,
      runLabel: "Run v1",
      criteriaVersion: ACTIVE_STUDY.version,
      totalPages: 0,
      validPages: 0,
      filteredNoisePages: 0,
      inclusionPassed: "0/4",
      exclusionCleared: 0,
      pendingReview: 0,
      workflowState: "need_more_info",
      updatedAt: "刚刚创建",
    };
    addScreeningCase(created);
    setSelectedFiles([]);
    setUploadFeedback(`已创建 ${trimmed} 并加入队列`);
  };

  const handleConfirmDelete = async () => {
    if (!pendingDelete) return;
    const removedId = pendingDelete.caseId;
    if (liveMode && pendingDelete.backendId) {
      setDeleting(true);
      try {
        const receipt = await purgeScreeningCaseApi(pendingDelete.backendId, deleteReason);
        await loadLiveCases();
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
      return;
    }
    deleteScreeningCase(removedId, deleteReason);
    setPendingDelete(null);
    setDeleteReason("");
    setQueueNotice(`已移出受试者 ${removedId}`);
  };

  return (
    <AppShell
      fullHeight
      topBar={
        <>
          <div className="flex items-center gap-3 whitespace-nowrap">
            <span className="text-[15px] font-bold text-[var(--ink-primary)]">受试者入组审核</span>
            <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-2 py-0.5 text-[11.5px] font-semibold text-[var(--brand)]">
              {versionLabel}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href="/studies"
              className="inline-flex h-8 items-center whitespace-nowrap rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-[12px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)]"
            >
              标准版本
            </Link>
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setUploadOpen((prev) => !prev);
                setUploadFeedback(null);
                setUploadError(null);
              }}
            >
              <UploadIcon />
              新建受试者与上传
            </Button>
          </div>
        </>
      }
    >
      <div className="flex h-full flex-col overflow-hidden">
        {/* eCollect-style Clinical Context Strip */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-surface)] px-5 py-2 text-[12px] text-[var(--ink-secondary)]">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <span className="max-w-[440px] truncate">
              <span className="text-[var(--ink-muted)]">项目：</span>
              <strong className="font-medium text-[var(--ink-primary)]">
                [{activeStudy?.code ?? ACTIVE_STUDY.code}] {activeStudy?.name ?? ACTIVE_STUDY.name}
              </strong>
            </span>
            <span>
              <span className="text-[var(--ink-muted)]">环境：</span>
              <strong className="font-mono-num font-semibold text-[var(--ink-primary)]">
                {liveMode ? "LIVE" : "DEMO"}
              </strong>
            </span>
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
          </div>
          <span className="font-mono-num text-[11.5px] text-[var(--ink-muted)]">
            GCP 四级隔离 · 脱敏归档
          </span>
        </div>

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <div className="flex min-w-0 flex-1 flex-col overflow-y-auto px-5 py-4">
            {/* eCollect-style Subject Toolbar */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <h1 className="text-[16px] font-bold text-[var(--ink-primary)]">受试者</h1>
                <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--bg-surface)] px-2 py-0.5 text-[12px] text-[var(--ink-muted)]">
                  共 {allRows.length} 例
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-3 text-[12px] text-[var(--ink-secondary)]">
                <label className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                  <input
                    type="checkbox"
                    checked={onlyPending}
                    onChange={(e) => setOnlyPending(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-[var(--border-strong)] accent-[var(--brand)]"
                  />
                  <span>仅看待复核 / 待补材</span>
                </label>

                <Link href="/reports" className="hover:text-[var(--brand)]">
                  导出汇总
                </Link>

                <input
                  type="search"
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="搜索受试者编号"
                  className="h-8 w-44 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)] outline-none placeholder:text-[var(--ink-muted)] focus:border-[var(--brand)]"
                />
              </div>
            </div>

            {liveError && (
              <div className="mt-3 flex items-center justify-between rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-3.5 py-2 text-[12px] font-semibold text-[var(--fail-ink)]">
                <span>{liveError}</span>
                <button
                  type="button"
                  onClick={() => void loadLiveCases()}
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
              liveMode={liveMode}
              loading={authMode === "checking"}
              onRequestDelete={(item) => {
                setPendingDelete(item);
                setDeleteReason("");
              }}
            />
          </div>

          <CaseUploadDrawer
            open={uploadOpen}
            onClose={() => setUploadOpen(false)}
            liveMode={liveMode}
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

      {pendingDelete && (
        <DeleteCaseConfirmModal
          caseId={pendingDelete.caseId}
          subtitle={pendingDelete.runLabel}
          workflowState={pendingDelete.workflowState}
          liveMode={liveMode && Boolean(pendingDelete.backendId)}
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
