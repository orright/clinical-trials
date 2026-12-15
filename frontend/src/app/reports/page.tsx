"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { ReportA4Preview } from "@/components/reports/report-a4-preview";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import { DownloadIcon } from "@/components/ui/icons";
import { ApiError, fetchStudiesApi, getAuthSession, type ApiStudy } from "@/lib/api-client";
import {
  downloadCaseReportApi,
  fetchCaseReportApi,
  fetchStudyReportsApi,
  type ApiReportArchiveItem,
  type ApiReportPayload,
} from "@/lib/api-reports";
import { fetchAssessmentRunsApi, type ApiAssessmentRunSummary } from "@/lib/api-runs";
import { buildStudyHref, recordRecentStudy } from "@/lib/portal-context";

function ReportsCenterInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlStudyId = searchParams.get("studyId") ?? "";
  const initialScreening = searchParams.get("case") ?? "";

  const [authenticated, setAuthenticated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [unauthorizedStudy, setUnauthorizedStudy] = useState(false);
  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [selectedStudyId, setSelectedStudyId] = useState("");
  const [archives, setArchives] = useState<ApiReportArchiveItem[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState("");
  const [runs, setRuns] = useState<ApiAssessmentRunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [report, setReport] = useState<ApiReportPayload | null>(null);
  const [loadingReport, setLoadingReport] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadArchiveForStudy = useCallback(
    async (studyId: string) => {
      const list = await fetchStudyReportsApi(studyId);
      setArchives(list);
      const preferred =
        (initialScreening
          ? list.find((a) => a.screening_id === initialScreening)
          : undefined) ??
        list.find((a) => a.latest_run_id !== null) ??
        list[0];
      if (preferred) {
        setSelectedCaseId(preferred.case_id);
        setSelectedRunId(preferred.latest_run_id ?? "");
      } else {
        setSelectedCaseId("");
        setSelectedRunId("");
        setReport(null);
      }
    },
    [initialScreening],
  );

  useEffect(() => {
    const load = () => {
      const session = getAuthSession();
      if (!session) {
        setAuthenticated(false);
        setLoading(false);
        return;
      }
      setAuthenticated(true);
      setLoading(true);
      setUnauthorizedStudy(false);
      setErrorMsg(null);
      void (async () => {
        try {
          const list = await fetchStudiesApi();
          setStudies(list);

          if (urlStudyId) {
            const matched = list.find((s) => s.id === urlStudyId);
            if (!matched) {
              setUnauthorizedStudy(true);
              setSelectedStudyId("");
              setArchives([]);
              setSelectedCaseId("");
              setReport(null);
              return;
            }
            setSelectedStudyId(matched.id);
            recordRecentStudy(session.user.id, matched.id, "reports");
            await loadArchiveForStudy(matched.id);
            return;
          }

          if (list[0]) {
            setSelectedStudyId(list[0].id);
            recordRecentStudy(session.user.id, list[0].id, "reports");
            router.replace(
              buildStudyHref("/reports", list[0].id, {
                case: initialScreening || undefined,
              }),
            );
            await loadArchiveForStudy(list[0].id);
          } else {
            setSelectedStudyId("");
            setArchives([]);
            setSelectedCaseId("");
            setReport(null);
          }
        } catch (err) {
          setErrorMsg(err instanceof ApiError ? err.message : "加载报告列表失败");
        } finally {
          setLoading(false);
        }
      })();
    };
    load();
    window.addEventListener("cra-auth-changed", load);
    return () => window.removeEventListener("cra-auth-changed", load);
  }, [initialScreening, loadArchiveForStudy, router, urlStudyId]);

  const handleSwitchStudy = (nextStudyId: string) => {
    if (!nextStudyId || nextStudyId === selectedStudyId) return;
    setNotice(null);
    setErrorMsg(null);
    router.replace(buildStudyHref("/reports", nextStudyId));
  };

  useEffect(() => {
    if (!selectedCaseId) {
      setRuns([]);
      setReport(null);
      return;
    }
    let cancelled = false;
    setLoadingReport(true);
    setErrorMsg(null);
    void (async () => {
      try {
        const runList = await fetchAssessmentRunsApi(selectedCaseId);
        const completedRuns = runList.filter((r) => r.status === "completed");
        if (cancelled) return;
        setRuns(completedRuns);
        const targetRun =
          completedRuns.find((r) => r.id === selectedRunId)?.id ?? completedRuns[0]?.id ?? "";
        if (!targetRun) {
          setReport(null);
          return;
        }
        if (targetRun !== selectedRunId) setSelectedRunId(targetRun);
        const payload = await fetchCaseReportApi(selectedCaseId, targetRun);
        if (!cancelled) setReport(payload);
      } catch (err) {
        if (!cancelled) {
          setReport(null);
          setErrorMsg(err instanceof ApiError ? err.message : "加载报告详情失败");
        }
      } finally {
        if (!cancelled) setLoadingReport(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selectedCaseId, selectedRunId]);

  const handleExport = async (format: "pdf" | "markdown" | "json") => {
    if (!report) return;
    setExporting(format);
    setNotice(null);
    setErrorMsg(null);
    try {
      const ext = format === "markdown" ? "md" : format;
      const fallback = `${report.screening_id}-Run-v${report.run_number}-入组审核评估报告.${ext}`;
      const res = await downloadCaseReportApi(report.case_id, format, fallback, report.run_id);
      setNotice(
        `已生成并下载正式脱敏报告 ${res.filename}（通道：${res.engine}，已写入只追加审计日志）`,
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : "导出正式报告失败");
    } finally {
      setExporting(null);
    }
  };

  const selectedArchive = archives.find((a) => a.case_id === selectedCaseId) ?? null;

  return (
    <AppShell
      fullHeight
      studyContext={{
        studies,
        activeStudyId: selectedStudyId,
        onSelectStudy: handleSwitchStudy,
        portalTab: "reports",
      }}
      topBar={
        <>
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h1 className="hidden truncate text-[14px] font-bold text-[var(--ink-primary)] xl:inline">
              审核报表
            </h1>
            {report && runs.length > 1 && (
              <select
                value={selectedRunId}
                onChange={(e) => setSelectedRunId(e.target.value)}
                className="font-mono-num h-7 cursor-pointer rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2 text-[12px] font-semibold text-[var(--brand)]"
              >
                {runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    Run v{r.run_number} ({r.criteria_version_label})
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={!report || exporting !== null}
              onClick={() => void handleExport("markdown")}
            >
              {exporting === "markdown" ? (
                "导出中…"
              ) : (
                <>
                  <span className="hidden md:inline">下载 Markdown</span>
                  <span className="md:hidden">MD</span>
                </>
              )}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={!report || exporting !== null}
              onClick={() => void handleExport("json")}
            >
              {exporting === "json" ? (
                "导出中…"
              ) : (
                <>
                  <span className="hidden md:inline">下载 JSON</span>
                  <span className="md:hidden">JSON</span>
                </>
              )}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!report || exporting !== null}
              onClick={() => void handleExport("pdf")}
            >
              <DownloadIcon />
              {exporting === "pdf" ? (
                "渲染中…"
              ) : (
                <>
                  <span className="hidden sm:inline">下载正式 PDF</span>
                  <span className="sm:hidden">PDF</span>
                </>
              )}
            </Button>
          </div>
        </>
      }
    >
      {loading ? (
        <div className="flex h-full items-center justify-center text-[13px] text-[var(--ink-muted)]">
          正在加载授权评估报告列表…
        </div>
      ) : !authenticated ? (
        <div className="flex h-full flex-col items-center justify-center gap-3 text-[13px] text-[var(--ink-secondary)]">
          <div>请先登录后查看和导出受试者入组审核评估报告</div>
          <Link href="/login">
            <Button variant="primary" size="sm">
              前往登录
            </Button>
          </Link>
        </div>
      ) : unauthorizedStudy ? (
        <div className="flex h-full flex-col items-center justify-center gap-3 px-6 text-center">
          <div className="text-[15px] font-bold text-[var(--ink-primary)]">
            无权查看指定试验项目的审核报表
          </div>
          <p className="max-w-md text-[12.5px] text-[var(--ink-secondary)]">
            该项目不存在或已撤销您的访问授权，请返回项目 Portal 重新选择授权项目。
          </p>
          <Link href="/portal?tab=reports">
            <Button variant="primary" size="sm">
              ← 返回项目 Portal
            </Button>
          </Link>
        </div>
      ) : (
        <div className="grid h-full grid-cols-1 overflow-y-auto lg:grid-cols-[276px_1fr] lg:overflow-hidden">
          <aside className="flex max-h-[200px] flex-col gap-1 overflow-y-auto border-b border-[var(--border)] bg-[var(--bg-surface)] p-3 lg:max-h-none lg:border-r lg:border-b-0 lg:p-3.5">
            <div className="px-2 pb-1.5 text-[12px] font-semibold text-[var(--ink-muted)]">
              授权受试者评估报告 ({archives.length})
            </div>
            {archives.length === 0 ? (
              <div className="px-2 py-6 text-[12px] text-[var(--ink-muted)]">
                当前试验暂无受试者案例
              </div>
            ) : (
              archives.map((item) => {
                const active = item.case_id === selectedCaseId;
                return (
                  <button
                    key={item.case_id}
                    type="button"
                    onClick={() => {
                      setSelectedCaseId(item.case_id);
                      setSelectedRunId(item.latest_run_id ?? "");
                      setNotice(null);
                    }}
                    className={`cursor-pointer rounded-[var(--radius-md)] px-3 py-2.5 text-left transition-colors ${
                      active
                        ? "bg-[var(--bg-selected)] shadow-[inset_3px_0_0_var(--brand)]"
                        : "hover:bg-[var(--bg-toolbar)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono-num text-[14px] font-bold text-[var(--ink-primary)]">
                        {item.screening_id}
                      </span>
                      <span className="rounded bg-[var(--bg-toolbar)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                        {item.workflow_status_zh}
                      </span>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11.5px] text-[var(--ink-secondary)]">
                      <span>
                        {item.derived_sex} · {item.derived_age_label}
                      </span>
                      <span className="font-mono-num text-[var(--ink-muted)]">
                        {item.latest_run_number ? `Run v${item.latest_run_number}` : "未审核"}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </aside>

          <section className="overflow-y-auto bg-[var(--bg-reader)] p-3.5 pb-8 md:p-6 md:pb-10">
            {(notice || errorMsg) && (
              <div
                className={`mx-auto mb-4 flex max-w-[840px] items-center justify-between rounded-[var(--radius-md)] px-4 py-2 text-[12px] font-semibold ${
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

            {loadingReport ? (
              <div className="py-16 text-center text-[13px] text-[var(--ink-muted)]">
                正在加载评估报告快照…
              </div>
            ) : report ? (
              <ReportA4Preview report={report} />
            ) : (
              <div className="mx-auto max-w-[600px] rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-10 text-center">
                <div className="text-[15px] font-bold text-[var(--ink-primary)]">
                  {selectedArchive
                    ? `${selectedArchive.screening_id} 尚无已完成的 AI 入排审核轮次`
                    : "请选择受试者查看评估报告"}
                </div>
                <p className="mt-1.5 text-[12.5px] text-[var(--ink-muted)]">
                  完成至少一轮 AI 入排审核后，即可在此在线预览并导出正式归档 PDF / Markdown / JSON 报告。
                </p>
                {selectedArchive && (
                  <Link href={`/cases/${encodeURIComponent(selectedArchive.screening_id)}`}>
                    <Button variant="primary" size="sm" className="mt-4">
                      前往工作台发起审核 →
                    </Button>
                  </Link>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </AppShell>
  );
}

export default function ReportsPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-screen items-center justify-center bg-[var(--bg-canvas)] text-[13px] text-[var(--ink-muted)]">
          正在加载报告中心…
        </div>
      }
    >
      <ReportsCenterInner />
    </Suspense>
  );
}
