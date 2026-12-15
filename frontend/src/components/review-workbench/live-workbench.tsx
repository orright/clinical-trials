"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  CaseTreeSidebar,
  type WorkbenchNavNode,
} from "@/components/review-workbench/case-tree-sidebar";
import {
  CriteriaPanel,
  QueriesPanel,
  SubjectInfoPanel,
} from "@/components/review-workbench/criteria-and-queries";
import { LiveDocumentPane } from "@/components/review-workbench/live-document-pane";
import {
  RunProgressBanner,
  type LiveRunProgress,
} from "@/components/review-workbench/run-progress-banner";
import { useCaseLiveSync } from "@/components/review-workbench/use-case-live-sync";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { ArrowLeftIcon } from "@/components/ui/icons";
import type { EligibilityImpact } from "@/components/ui/status-badge";
import { buildStudyHref } from "@/lib/portal-context";
import {
  retryDocumentParseApi,
  uploadCaseDocumentApi,
  type ApiCaseDetail,
} from "@/lib/api-cases";
import { ApiError } from "@/lib/api-client";
import {
  createCaseQueryApi,
  fetchAssessmentRunDetailApi,
  fetchAssessmentRunsApi,
  fetchCaseByScreeningIdApi,
  fetchCaseQueriesApi,
  fetchDocumentPagesApi,
  overrideCriterionApi,
  restoreFilteredPageApi,
  revokeCaseQueryApi,
  startAssessmentRunApi,
  transitionCaseWorkflowApi,
  type ApiAssessmentRunDetail,
  type ApiAssessmentRunSummary,
  type ApiCaseQuery,
  type ApiCriterionAssessment,
  type ApiDocumentPage,
} from "@/lib/api-runs";

const WORKFLOW_ZH: Record<string, string> = {
  open: "审核中",
  need_more_info: "退回补材",
  finalized: "已定稿锁定",
  amended: "修订重开",
};

export function LiveCaseWorkbench({ initialCase }: { initialCase: ApiCaseDetail }) {
  const [caseDetail, setCaseDetail] = useState<ApiCaseDetail>(initialCase);
  const [selectedNode, setSelectedNode] = useState<WorkbenchNavNode>({ kind: "subject_info" });
  const [activeDocId, setActiveDocId] = useState<string>(initialCase.documents[0]?.id ?? "");
  const [pages, setPages] = useState<ApiDocumentPage[]>([]);
  const [activePageNum, setActivePageNum] = useState<number>(1);
  const [includeRaw, setIncludeRaw] = useState(false);
  const [rawError, setRawError] = useState<string | null>(null);

  const [runs, setRuns] = useState<ApiAssessmentRunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<ApiAssessmentRunDetail | null>(null);
  const [queries, setQueries] = useState<ApiCaseQuery[]>([]);
  const [runningAi, setRunningAi] = useState(false);
  const [liveRunJob, setLiveRunJob] = useState<LiveRunProgress | null>(null);
  const [uploading, setUploading] = useState(false);
  const [retryingDocId, setRetryingDocId] = useState<string | null>(null);
  const [bannerMsg, setBannerMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [mobileTreeOpen, setMobileTreeOpen] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const refreshCaseDetail = useCallback(async () => {
    const updated = await fetchCaseByScreeningIdApi(caseDetail.screening_id);
    setCaseDetail(updated);
    return updated;
  }, [caseDetail.screening_id]);

  const loadRunsAndQueries = useCallback(async (cid: string, preferredRunId?: string | null) => {
    const [runList, queryList] = await Promise.all([
      fetchAssessmentRunsApi(cid),
      fetchCaseQueriesApi(cid),
    ]);
    setRuns(runList);
    setQueries(queryList);
    const inFlight = runList.find((r) => r.status === "queued" || r.status === "running");
    if (inFlight) {
      setRunningAi(true);
      setLiveRunJob((prev) =>
        prev?.runId === inFlight.id
          ? prev
          : {
              runId: inFlight.id,
              runNumber: inFlight.run_number,
              progress: inFlight.status === "running" ? 25 : 10,
              stageLabel: "正在执行云端医学事实抽取与并行入排推理…",
            },
      );
    }
    const targetId =
      preferredRunId ??
      runList.find((r) => r.status === "completed")?.id ??
      runList[0]?.id;
    if (targetId) {
      setActiveRun(await fetchAssessmentRunDetailApi(cid, targetId));
    }
  }, []);

  useEffect(() => {
    void loadRunsAndQueries(caseDetail.id);
  }, [caseDetail.id, loadRunsAndQueries]);

  const loadPages = useCallback(
    async (docId: string, rawFlag: boolean) => {
      if (!docId) return;
      setRawError(null);
      try {
        setPages(await fetchDocumentPagesApi(caseDetail.id, docId, rawFlag));
      } catch (err) {
        if (rawFlag && err instanceof ApiError && err.status === 403) {
          setRawError(err.message);
          setIncludeRaw(false);
          setPages(await fetchDocumentPagesApi(caseDetail.id, docId, false));
        } else {
          setErrorMsg(err instanceof ApiError ? err.message : "加载文档分页失败");
        }
      }
    },
    [caseDetail.id],
  );

  useEffect(() => {
    if (activeDocId) void loadPages(activeDocId, includeRaw);
  }, [activeDocId, includeRaw, loadPages]);

  const parsingDocIds = caseDetail.documents
    .filter(
      (d) =>
        d.parse_status === "parsing" ||
        d.parse_status === "uploading" ||
        d.parse_status === "verifying",
    )
    .map((d) => d.id);

  const hasPendingDocs = uploading || retryingDocId !== null || parsingDocIds.length > 0;
  const parsedDocCount = caseDetail.documents.filter((d) => d.parse_status === "parsed").length;
  const runDisabled = runningAi || hasPendingDocs || parsedDocCount === 0;
  const runDisabledReason = runningAi
    ? "正在执行入排审核…"
    : hasPendingDocs
      ? `尚有 ${Math.max(1, parsingDocIds.length)} 份临床材料正在上传或解析，请等待全部解析完成后再发起审核`
      : parsedDocCount === 0
        ? "暂无已完成解析的临床材料，请先上传并等待解析完成"
        : undefined;

  const handleFinishRun = useCallback(
    async (runId: string) => {
      const detail = await fetchAssessmentRunDetailApi(caseDetail.id, runId);
      setLiveRunJob(null);
      setRunningAi(false);
      setActiveRun(detail);
      await refreshCaseDetail();
      await loadRunsAndQueries(caseDetail.id, detail.id);
      setSelectedNode({ kind: "criteria", section: "all" });
      if (detail.status === "completed") {
        setBannerMsg(
          `已完成 Run v${detail.run_number}（${detail.criteria_version_label}），共评估 ${detail.criteria_assessments.length} 条标准`,
        );
      } else if (detail.status === "failed") {
        setErrorMsg(`Run v${detail.run_number} 审核失败：${detail.error_message || "云端推理异常"}`);
      }
    },
    [caseDetail.id, loadRunsAndQueries, refreshCaseDetail],
  );

  useCaseLiveSync({
    caseId: caseDetail.id,
    parsingDocIds,
    liveRunId: liveRunJob?.runId ?? null,
    activeDocId,
    includeRaw,
    refreshCaseDetail,
    loadPages,
    onUpdateRunJob: setLiveRunJob,
    onFinishRun: handleFinishRun,
  });

  const handleSelectNode = (node: WorkbenchNavNode) => {
    setSelectedNode(node);
    setMobileTreeOpen(false);
    if (node.kind === "document") {
      setActiveDocId(node.docId);
      setActivePageNum(1);
    }
  };

  const handleTriggerUpload = () => fileInputRef.current?.click();

  const handleFilesSelected = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setErrorMsg(null);
    setBannerMsg(null);
    const list = Array.from(files);
    const failed: string[] = [];
    let lastUploadedId: string | null = null;
    try {
      for (const file of list) {
        try {
          const doc = await uploadCaseDocumentApi(caseDetail.id, file);
          lastUploadedId = doc.id;
        } catch (err) {
          failed.push(`${file.name}（${err instanceof ApiError ? err.message : "上传失败"}）`);
        }
      }
      await refreshCaseDetail();
      if (lastUploadedId) {
        setActiveDocId(lastUploadedId);
        setActivePageNum(1);
        setSelectedNode({ kind: "document", docId: lastUploadedId });
      }
      if (failed.length > 0) {
        setErrorMsg(`部分文件上传失败：${failed.join("；")}`);
      } else {
        setBannerMsg(`已上传 ${list.length} 份补充材料，系统正在后台执行云端 OCR 与 PII 脱敏`);
      }
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleRetryDocument = async (docId: string) => {
    setRetryingDocId(docId);
    setErrorMsg(null);
    setBannerMsg(null);
    try {
      await retryDocumentParseApi(caseDetail.id, docId, false);
      await refreshCaseDetail();
      setBannerMsg("已重新发起后台 OCR 解析与脱敏，完成后将自动刷新");
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "重试文档解析失败");
    } finally {
      setRetryingDocId(null);
    }
  };

  const handleStartRun = async () => {
    setRunningAi(true);
    setErrorMsg(null);
    setBannerMsg(null);
    try {
      const created = await startAssessmentRunApi(caseDetail.id, false);
      if (created.status === "completed") {
        setActiveRun(created);
        await refreshCaseDetail();
        await loadRunsAndQueries(caseDetail.id, created.id);
        setSelectedNode({ kind: "criteria", section: "all" });
        setRunningAi(false);
        return;
      }
      setLiveRunJob({
        runId: created.id,
        runNumber: created.run_number,
        progress: 10,
        stageLabel: "已进入后台队列，准备执行两阶段入排审核…",
      });
    } catch (err) {
      setRunningAi(false);
      setErrorMsg(err instanceof ApiError ? err.message : "发起入排审核失败");
    }
  };

  const handleSaveOverride = async (
    row: ApiCriterionAssessment,
    verdict: EligibilityImpact,
    note: string,
  ): Promise<boolean> => {
    if (!activeRun || note.trim().length < 2) {
      setErrorMsg("请填写不少于 2 字的人工改判依据");
      return false;
    }
    setErrorMsg(null);
    try {
      await overrideCriterionApi(caseDetail.id, activeRun.id, row.criterion_code, verdict, note.trim());
      await loadRunsAndQueries(caseDetail.id, activeRun.id);
      setBannerMsg(`已保存 ${row.criterion_code} 人工复核结论并写入审计日志`);
      return true;
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "保存改判失败");
      return false;
    }
  };

  const handleTransition = async (target: "need_more_info" | "finalized" | "amended") => {
    setErrorMsg(null);
    try {
      await transitionCaseWorkflowApi(
        caseDetail.id,
        target,
        caseDetail.version,
        target === "amended" ? "授权修订重开以便补充复核" : "",
      );
      await refreshCaseDetail();
      setBannerMsg(`案例状态已更新为「${WORKFLOW_ZH[target] ?? target}」`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "状态流转失败");
    }
  };

  const handleRestorePage = async (pageNum: number) => {
    if (!activeDocId) return;
    try {
      await restoreFilteredPageApi(caseDetail.id, activeDocId, pageNum);
      await loadPages(activeDocId, includeRaw);
      await refreshCaseDetail();
      setBannerMsg(`已人工恢复第 P${pageNum} 页纳入有效解析范围`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "恢复页面失败");
    }
  };

  return (
    <AppShell
      fullHeight
      railStudyId={caseDetail.study_id}
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2">
            <Link
              href={buildStudyHref("/cases", caseDetail.study_id)}
              className="inline-flex h-[30px] shrink-0 items-center gap-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-toolbar)] px-2.5 text-[12px] font-semibold text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:bg-[var(--bg-selected)] hover:text-[var(--brand)]"
            >
              <ArrowLeftIcon width={13} height={13} />
              <span className="hidden sm:inline">返回队列</span>
            </Link>
            <span className="hidden text-[var(--border-strong)] sm:inline">/</span>
            <span className="font-mono-num truncate text-[14px] font-bold text-[var(--ink-primary)]">
              {caseDetail.screening_id}
            </span>
            <span className="hidden truncate text-[12.5px] text-[var(--ink-muted)] lg:inline">
              受试者入组审核工作台
            </span>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-1.5 sm:shrink-0 sm:flex-nowrap sm:gap-2">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.jpg,.jpeg,.png,.webp,.docx,.txt"
              className="hidden"
              onChange={(e) => void handleFilesSelected(e.target.files)}
            />
            <Button variant="secondary" size="sm" disabled={uploading} onClick={handleTriggerUpload}>
              {uploading ? "上传中…" : <><span className="hidden sm:inline">补充上传材料</span><span className="sm:hidden">补传</span></>}
            </Button>
            {activeRun && (
              <Link
                href={buildStudyHref("/reports", caseDetail.study_id, {
                  case: caseDetail.screening_id,
                })}
              >
                <Button variant="secondary" size="sm">
                  <span className="hidden md:inline">预览 / 导出报告</span>
                  <span className="md:hidden">报告</span>
                </Button>
              </Link>
            )}
            {caseDetail.workflow_status === "finalized" ? (
              <Button variant="secondary" size="sm" onClick={() => void handleTransition("amended")}>
                修订重开
              </Button>
            ) : (
              <>
                <span className="hidden md:inline-flex">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void handleTransition("need_more_info")}
                  >
                    退回补材
                  </Button>
                </span>
                {activeRun && (
                  <span className="hidden sm:inline-flex">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => void handleTransition("finalized")}
                    >
                      定稿锁定
                    </Button>
                  </span>
                )}
                <Button
                  variant="primary"
                  size="sm"
                  disabled={runDisabled}
                  title={runDisabledReason}
                  onClick={() => void handleStartRun()}
                >
                  {runningAi ? (
                    "审核中…"
                  ) : hasPendingDocs ? (
                    "解析中…"
                  ) : activeRun ? (
                    <>
                      <span className="hidden sm:inline">重新审核 (Run v{runs.length + 1})</span>
                      <span className="sm:hidden">重审 v{runs.length + 1}</span>
                    </>
                  ) : (
                    <>
                      <span className="hidden sm:inline">发起 AI 入排审核</span>
                      <span className="sm:hidden">发起审核</span>
                    </>
                  )}
                </Button>
              </>
            )}
          </div>
        </>
      }
    >
      <div className="flex h-full flex-col overflow-hidden">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-1.5 text-[11.5px] text-[var(--ink-secondary)] md:px-5 md:text-[12px]">
          <span>
            <span className="text-[var(--ink-muted)]">中心：</span>
            <strong className="font-medium text-[var(--ink-primary)]">
              [{caseDetail.site_code}] {caseDetail.site_name}
            </strong>
          </span>
          <span>
            <span className="text-[var(--ink-muted)]">受试者：</span>
            <strong className="font-mono-num font-semibold text-[var(--ink-primary)]">
              {caseDetail.screening_id}
            </strong>
          </span>
          {runs.length > 0 && (
            <label className="inline-flex items-center gap-1">
              <span className="text-[var(--ink-muted)]">审核轮次：</span>
              <select
                value={activeRun?.id ?? ""}
                onChange={(e) => void loadRunsAndQueries(caseDetail.id, e.target.value)}
                className="font-mono-num cursor-pointer bg-transparent font-semibold text-[var(--brand)] outline-none"
              >
                {runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    Run v{r.run_number} ({r.criteria_version_label})
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-3 py-2 md:px-5 md:py-2.5">
          <div className="flex flex-wrap items-center gap-2 md:gap-3">
            <Link
              href="/cases"
              aria-label="返回受试者列表"
              className="inline-flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[15px] text-[var(--ink-secondary)] hover:bg-[var(--bg-surface)] hover:text-[var(--brand)]"
            >
              ←
            </Link>
            <button
              type="button"
              onClick={() => setMobileTreeOpen(true)}
              className="inline-flex h-7 cursor-pointer items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 text-[12px] font-semibold text-[var(--ink-primary)] lg:hidden"
            >
              ☰ 目录
            </button>
            <span className="font-mono-num hidden text-[16px] font-bold text-[var(--ink-primary)] sm:inline">
              {caseDetail.screening_id}
            </span>
            <span className="rounded-[var(--radius-sm)] bg-[var(--border)]/70 px-2 py-0.5 text-[11.5px] font-medium text-[var(--ink-secondary)] md:text-[12px]">
              {WORKFLOW_ZH[caseDetail.workflow_status] ?? caseDetail.workflow_status}
            </span>
            <select
              value={selectedNode.kind === "criteria" ? selectedNode.section : "all"}
              onChange={(e) =>
                setSelectedNode({
                  kind: "criteria",
                  section: e.target.value as "all" | "inclusion" | "exclusion",
                })
              }
              className="h-7 cursor-pointer rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 text-[12px] text-[var(--ink-primary)]"
            >
              <option value="all">全部评估标准</option>
              <option value="inclusion">仅看入选标准</option>
              <option value="exclusion">仅看排除标准</option>
            </select>
          </div>
          <button
            type="button"
            onClick={() => setSelectedNode({ kind: "queries" })}
            className="cursor-pointer text-[12px] text-[var(--ink-secondary)] hover:text-[var(--brand)]"
          >
            质疑：<strong className="font-mono-num text-[var(--ink-primary)]">{queries.length}</strong>
          </button>
        </div>

        {/* Mobile Quick View Tabs (< lg) */}
        <div className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] lg:hidden">
          {(
            [
              {
                key: "subject",
                label: "受试者信息",
                active: selectedNode.kind === "subject_info",
                onClick: () => handleSelectNode({ kind: "subject_info" }),
              },
              {
                key: "criteria",
                label: `入排评估 (${activeRun ? activeRun.criteria_assessments.length : 0})`,
                active: selectedNode.kind === "criteria",
                onClick: () => handleSelectNode({ kind: "criteria", section: "all" }),
              },
              {
                key: "docs",
                label: `临床材料 (${caseDetail.documents.length})`,
                active: selectedNode.kind === "document",
                onClick: () => {
                  const targetDoc = activeDocId || caseDetail.documents[0]?.id;
                  if (targetDoc) handleSelectNode({ kind: "document", docId: targetDoc });
                  else setMobileTreeOpen(true);
                },
              },
              {
                key: "queries",
                label: `质疑 (${queries.length})`,
                active: selectedNode.kind === "queries",
                onClick: () => handleSelectNode({ kind: "queries" }),
              },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={tab.onClick}
              className={`shrink-0 cursor-pointer rounded-[var(--radius-sm)] px-2.5 py-1 font-semibold whitespace-nowrap transition-colors ${
                tab.active
                  ? "bg-[var(--brand)] text-white"
                  : "bg-[var(--bg-toolbar)] text-[var(--ink-secondary)]"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {liveRunJob && <RunProgressBanner job={liveRunJob} />}

        {(bannerMsg || errorMsg || rawError) && (
          <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--bg-surface)] px-5 py-2 text-[12px]">
            <span className={errorMsg || rawError ? "font-semibold text-[var(--fail-ink)]" : "font-medium text-[var(--pass-ink)]"}>
              {errorMsg || rawError || bannerMsg}
            </span>
            <button
              type="button"
              onClick={() => {
                setBannerMsg(null);
                setErrorMsg(null);
                setRawError(null);
              }}
              className="cursor-pointer font-semibold text-[var(--brand)] hover:underline"
            >
              关闭
            </button>
          </div>
        )}

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <CaseTreeSidebar
            caseDetail={caseDetail}
            activeRun={activeRun}
            queryCount={queries.length}
            selectedNode={selectedNode}
            onSelectNode={handleSelectNode}
            onTriggerUpload={handleTriggerUpload}
            uploading={uploading}
            mobileOpen={mobileTreeOpen}
            onCloseMobile={() => setMobileTreeOpen(false)}
          />

          <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-surface)]">
            {selectedNode.kind === "document" ? (
              <LiveDocumentPane
                caseId={caseDetail.id}
                documents={caseDetail.documents}
                activeDocId={activeDocId}
                onSelectDoc={(docId) => {
                  setActiveDocId(docId);
                  setActivePageNum(1);
                }}
                pages={pages}
                activePageNum={activePageNum}
                onSelectPage={setActivePageNum}
                includeRaw={includeRaw}
                onToggleRaw={() => setIncludeRaw((prev) => !prev)}
                onRestorePage={(num) => void handleRestorePage(num)}
                onRetryDoc={(docId) => void handleRetryDocument(docId)}
                retryingDocId={retryingDocId}
                onTriggerUpload={handleTriggerUpload}
                uploading={uploading}
              />
            ) : (
              <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 md:px-7 md:py-5">
                {selectedNode.kind === "subject_info" && (
                  <SubjectInfoPanel
                    caseDetail={caseDetail}
                    activeRun={activeRun}
                    runningAi={runningAi}
                    runDisabled={runDisabled}
                    runDisabledReason={runDisabledReason}
                    hasPendingDocs={hasPendingDocs}
                    uploading={uploading}
                    retryingDocId={retryingDocId}
                    onStartRun={() => void handleStartRun()}
                    onTriggerUpload={handleTriggerUpload}
                    onRetryDoc={(docId) => void handleRetryDocument(docId)}
                  />
                )}

                {selectedNode.kind === "criteria" && (
                  <CriteriaPanel
                    section={selectedNode.section}
                    activeRun={activeRun}
                    runningAi={runningAi}
                    runDisabled={runDisabled}
                    runDisabledReason={runDisabledReason}
                    hasPendingDocs={hasPendingDocs}
                    onStartRun={() => void handleStartRun()}
                    onJumpEvidence={(docId, page) => {
                      setActiveDocId(docId);
                      setActivePageNum(page);
                      setSelectedNode({ kind: "document", docId });
                    }}
                    onSaveOverride={handleSaveOverride}
                  />
                )}

                {selectedNode.kind === "queries" && (
                  <QueriesPanel
                    caseDetail={caseDetail}
                    queries={queries}
                    onAddQuery={async (text) => {
                      try {
                        await createCaseQueryApi(caseDetail.id, text);
                        await loadRunsAndQueries(caseDetail.id, activeRun?.id);
                      } catch (err) {
                        setErrorMsg(err instanceof ApiError ? err.message : "创建质疑失败");
                      }
                    }}
                    onRevokeQuery={async (queryId) => {
                      await revokeCaseQueryApi(caseDetail.id, queryId);
                      await loadRunsAndQueries(caseDetail.id, activeRun?.id);
                    }}
                  />
                )}
              </div>
            )}

            <div className="hidden items-center justify-between border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-6 py-2 text-[11.5px] text-[var(--ink-muted)] sm:flex">
              <span className="font-mono-num">
                更新时间：{caseDetail.updated_at.slice(0, 19).replace("T", " ")} | 标准版本：
                {activeRun?.criteria_version_label ?? "V2.1"}
              </span>
              <span>本系统仅作临床资料核查辅助，最终入组资格须由 PI 确认</span>
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  );
}
