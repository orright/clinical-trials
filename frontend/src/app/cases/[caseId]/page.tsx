"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { AuditTable } from "@/components/review-workbench/audit-table";
import { DocumentReader } from "@/components/review-workbench/document-reader";
import { LiveCaseWorkbench } from "@/components/review-workbench/live-workbench";
import {
  ReturnForInfoModal,
  RunCompareModal,
} from "@/components/review-workbench/workbench-modals";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/button";
import type { ApiCaseDetail } from "@/lib/api-cases";
import { getAuthSession } from "@/lib/api-client";
import { fetchCaseByScreeningIdApi } from "@/lib/api-runs";
import {
  getResolvedCases,
  getResolvedCriteria,
  useWorkspaceState,
} from "@/lib/clinical-store";
import type { DocTabKey } from "@/lib/mock-clinical-data";

export default function CaseReviewWorkbenchPage() {
  const params = useParams<{ caseId: string }>();
  const caseId = params?.caseId ?? "S02-0148";

  const [liveCase, setLiveCase] = useState<ApiCaseDetail | null>(null);
  const [liveChecked, setLiveChecked] = useState(false);

  useEffect(() => {
    const session = getAuthSession();
    if (!session) {
      setLiveChecked(true);
      return;
    }
    let active = true;
    void fetchCaseByScreeningIdApi(caseId)
      .then((res) => {
        if (active) setLiveCase(res);
      })
      .catch(() => {
        if (active) setLiveCase(null);
      })
      .finally(() => {
        if (active) setLiveChecked(true);
      });
    return () => {
      active = false;
    };
  }, [caseId]);

  const {
    state,
    saveCriterionOverride,
    addDiscrepancyQuery,
    removeDiscrepancyQuery,
    recordReturnForInfo,
  } = useWorkspaceState();

  const resolvedCases = getResolvedCases(state);
  const currentCase =
    resolvedCases.find((item) => item.caseId === caseId) ?? resolvedCases[0];
  const resolvedRows = getResolvedCriteria(state, currentCase?.caseId ?? "S02-0148");
  const caseQueries = state.queries[currentCase?.caseId ?? "S02-0148"] ?? [];
  const returnRecord = state.returns[currentCase?.caseId ?? "S02-0148"];

  const [activeCode, setActiveCode] = useState("EXC-05");
  const [activeDoc, setActiveDoc] = useState<DocTabKey>("labs");
  const [pageLabel, setPageLabel] = useState("P4 / 11");
  const [narrowPane, setNarrowPane] = useState<"audit" | "reader">("audit");
  const [compareOpen, setCompareOpen] = useState(false);
  const [returnOpen, setReturnOpen] = useState(false);

  if (!liveChecked) {
    return (
      <AppShell fullHeight topBar={<span className="text-[14px] font-bold">加载案例工作台…</span>}>
        <div className="flex h-full items-center justify-center text-[13px] text-[var(--ink-muted)]">
          正在读取受试者 {caseId} 的解析文档与审核轮次…
        </div>
      </AppShell>
    );
  }

  if (liveCase) {
    return <LiveCaseWorkbench initialCase={liveCase} />;
  }

  const pendingCount = resolvedRows.filter((r) => r.impact === "uncertain").length;
  const exc05Pending = resolvedRows.some(
    (r) => r.code === "EXC-05" && r.impact === "uncertain",
  );

  return (
    <AppShell
      fullHeight
      topBar={
        <>
          <div className="flex min-w-0 items-center gap-2 whitespace-nowrap text-[var(--ink-secondary)]">
            <Link
              href="/cases"
              className="inline-flex h-7 items-center rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-toolbar)] px-2 text-[12px] font-semibold text-[var(--ink-primary)] hover:border-[var(--brand)] hover:text-[var(--brand)]"
            >
              ← 队列
            </Link>
            <Link href="/studies" className="hidden hover:text-[var(--ink-primary)] md:inline">
              {currentCase.studyCode}
            </Link>
            <span className="hidden md:inline">/</span>
            <span className="font-mono-num text-[16px] font-bold text-[var(--ink-primary)]">
              {currentCase.caseId}
            </span>
            <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-2 py-0.5 text-[12px] font-semibold text-[var(--brand)]">
              {currentCase.runLabel} · {currentCase.criteriaVersion}
            </span>
            {returnRecord && (
              <span className="rounded-[var(--radius-sm)] bg-[var(--warn-bg)] px-2 py-0.5 text-[12px] font-semibold text-[var(--warn-ink)]">
                已退回补材 ({returnRecord.items.length}项)
              </span>
            )}
          </div>

          <div className="tabular-num hidden items-center gap-3.5 whitespace-nowrap text-[12px] text-[var(--ink-secondary)] xl:flex">
            <span>
              {currentCase.sex} · {currentCase.ageLabel}
            </span>
            <span>ICF {currentCase.icfDate}</span>
            <span>筛选日 {currentCase.screeningDate}</span>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => setCompareOpen(true)}>
              对比 Run v1
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setReturnOpen(true)}>
              退回补材
            </Button>
            <Link
              href={`/reports?case=${currentCase.caseId}`}
              className={`inline-flex h-8 items-center justify-center whitespace-nowrap rounded-[var(--radius-md)] border px-3 text-[12px] font-semibold transition-colors ${
                pendingCount === 0
                  ? "border-[var(--brand)] bg-[var(--brand)] text-white hover:bg-[var(--brand-hover)]"
                  : "border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-primary)] hover:border-[var(--brand)] hover:text-[var(--brand)]"
              }`}
            >
              {pendingCount > 0 ? `预览评估报告 (待核 ${pendingCount})` : "定稿并导出报告"}
            </Link>
          </div>
        </>
      }
    >
      <div className="flex h-full flex-col overflow-hidden">
        {/* Tablet / Narrow Context + Pane Switcher (visible below xl 1280px so 1024x768 has zero clipping) */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-4 py-1.5 xl:hidden">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setNarrowPane("audit")}
              className={`cursor-pointer rounded-[var(--radius-sm)] px-3 py-1 text-[12px] font-semibold ${
                narrowPane === "audit"
                  ? "bg-[var(--brand)] text-white"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              入排核查表 (9)
            </button>
            <button
              type="button"
              onClick={() => setNarrowPane("reader")}
              className={`cursor-pointer rounded-[var(--radius-sm)] px-3 py-1 text-[12px] font-semibold ${
                narrowPane === "reader"
                  ? "bg-[var(--brand)] text-white"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              原始病历与化验单 ({pageLabel})
            </button>
          </div>

          <div className="tabular-num flex items-center gap-3 text-[12px] text-[var(--ink-secondary)]">
            <span>
              {currentCase.sex} · {currentCase.ageLabel}
            </span>
            <span>ICF {currentCase.icfDate}</span>
            <span>筛选日 {currentCase.screeningDate}</span>
          </div>
        </div>

        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden xl:grid-cols-[594px_1fr]">
          <div
            className={`min-h-0 overflow-hidden ${
              narrowPane === "reader" ? "block" : "hidden xl:block"
            }`}
          >
            <DocumentReader
              activeDoc={activeDoc}
              pageLabel={pageLabel}
              screeningId={currentCase.caseId}
              totalPages={currentCase.totalPages}
              filteredNoisePages={currentCase.filteredNoisePages}
              onSelectDoc={(doc, page) => {
                setActiveDoc(doc);
                setPageLabel(page);
              }}
            />
          </div>
          <div
            className={`min-h-0 overflow-hidden ${
              narrowPane === "audit" ? "block" : "hidden xl:block"
            }`}
          >
            <AuditTable
              rows={resolvedRows}
              activeCode={activeCode}
              queries={caseQueries}
              onSelectRow={(code, doc, page) => {
                setActiveCode(code);
                setActiveDoc(doc);
                setPageLabel(page);
              }}
              onSaveOverride={(code, impact, note) =>
                saveCriterionOverride(currentCase.caseId, code, impact, note)
              }
              onCreateQuery={(text) => addDiscrepancyQuery(currentCase.caseId, text)}
              onRemoveQuery={(qId) => removeDiscrepancyQuery(currentCase.caseId, qId)}
            />
          </div>
        </div>
      </div>

      <RunCompareModal
        open={compareOpen}
        onClose={() => setCompareOpen(false)}
        caseId={currentCase.caseId}
      />
      <ReturnForInfoModal
        open={returnOpen}
        onClose={() => setReturnOpen(false)}
        caseId={currentCase.caseId}
        exc05Pending={exc05Pending}
        queries={caseQueries}
        onConfirm={(items, comment) =>
          recordReturnForInfo(currentCase.caseId, items, comment)
        }
      />
    </AppShell>
  );
}
