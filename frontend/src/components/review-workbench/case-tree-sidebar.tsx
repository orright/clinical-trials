"use client";

import { useState } from "react";

import { ProgressDot, QueryStatusDot } from "@/components/ui/progress-dot";
import type { ApiCaseDetail } from "@/lib/api-cases";
import type { ApiAssessmentRunDetail } from "@/lib/api-runs";

export type WorkbenchNavNode =
  | { kind: "subject_info" }
  | { kind: "criteria"; section: "all" | "inclusion" | "exclusion" }
  | { kind: "document"; docId: string }
  | { kind: "queries" };

interface CaseTreeSidebarProps {
  caseDetail: ApiCaseDetail;
  activeRun: ApiAssessmentRunDetail | null;
  queryCount: number;
  selectedNode: WorkbenchNavNode;
  onSelectNode: (node: WorkbenchNavNode) => void;
  onTriggerUpload?: () => void;
  uploading?: boolean;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

export function CaseTreeSidebar({
  caseDetail,
  activeRun,
  queryCount,
  selectedNode,
  onSelectNode,
  onTriggerUpload,
  uploading = false,
  mobileOpen = false,
  onCloseMobile,
}: CaseTreeSidebarProps) {
  const [criteriaOpen, setCriteriaOpen] = useState(true);
  const [docsOpen, setDocsOpen] = useState(true);

  const incItems =
    activeRun?.criteria_assessments.filter((c) => c.criterion_type === "inclusion") ?? [];
  const excItems =
    activeRun?.criteria_assessments.filter((c) => c.criterion_type === "exclusion") ?? [];
  const incDone = incItems.filter(
    (c) => c.effective_impact !== "insufficient" && c.effective_impact !== "uncertain",
  ).length;
  const excDone = excItems.filter(
    (c) => c.effective_impact !== "insufficient" && c.effective_impact !== "uncertain",
  ).length;

  const isSelected = (candidate: WorkbenchNavNode) => {
    if (selectedNode.kind !== candidate.kind) return false;
    if (candidate.kind === "criteria" && selectedNode.kind === "criteria") {
      return candidate.section === selectedNode.section;
    }
    if (candidate.kind === "document" && selectedNode.kind === "document") {
      return candidate.docId === selectedNode.docId;
    }
    return true;
  };

  const rowCls = (active: boolean) =>
    `flex w-full cursor-pointer items-center justify-between gap-2 px-3.5 py-2 text-left text-[12.5px] transition-colors ${
      active
        ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)]"
        : "text-[var(--ink-primary)] hover:bg-[var(--bg-surface)]/80"
    }`;

  const selectAndClose = (node: WorkbenchNavNode) => {
    onSelectNode(node);
    onCloseMobile?.();
  };

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-950/45 lg:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`${
          mobileOpen
            ? "fixed inset-y-0 left-0 z-50 flex w-[280px] max-w-[85vw] shadow-2xl"
            : "hidden"
        } shrink-0 flex-col overflow-y-auto border-r border-[var(--border)] bg-[var(--bg-toolbar)] py-2 lg:static lg:z-auto lg:flex lg:w-[264px] lg:shadow-none`}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] px-3.5 pb-2 lg:hidden">
          <span className="text-[13px] font-bold text-[var(--ink-primary)]">案例目录与材料</span>
          <button
            type="button"
            onClick={onCloseMobile}
            className="cursor-pointer rounded px-2 py-1 text-[12px] font-semibold text-[var(--brand)] hover:bg-[var(--bg-surface)]"
          >
            关闭
          </button>
        </div>
        {/* Subject Overview Node */}
        <button
          type="button"
          onClick={() => selectAndClose({ kind: "subject_info" })}
          className={rowCls(isSelected({ kind: "subject_info" }))}
        >
        <span className="truncate">受试者信息</span>
        <span className="flex items-center gap-1.5">
          <ProgressDot done={1} total={1} />
          <QueryStatusDot count={queryCount} alertLevel={caseDetail.identity_alert_level} />
        </span>
      </button>

      {/* Folder 1: Criteria Evaluation (Screening Period) */}
      <div className="mt-1">
        <button
          type="button"
          onClick={() => setCriteriaOpen((p) => !p)}
          className="flex w-full cursor-pointer items-center justify-between px-3 py-2 text-left text-[12.5px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-surface)]/70"
        >
          <span className="flex items-center gap-1.5 truncate">
            <span className="text-[10px] text-[var(--ink-muted)]">{criteriaOpen ? "▾" : "▸"}</span>
            <span>筛选期入排评估</span>
          </span>
          <ProgressDot
            done={incDone + excDone}
            total={Math.max(incItems.length + excItems.length, 1)}
          />
        </button>

        {criteriaOpen && (
          <div className="pl-4">
            <button
              type="button"
              onClick={() => onSelectNode({ kind: "criteria", section: "all" })}
              className={rowCls(isSelected({ kind: "criteria", section: "all" }))}
            >
              <span className="truncate">
                全部标准 ({activeRun ? activeRun.criteria_assessments.length : 0})
              </span>
              <ProgressDot
                done={incDone + excDone}
                total={Math.max(incItems.length + excItems.length, 1)}
              />
            </button>
            <button
              type="button"
              onClick={() => onSelectNode({ kind: "criteria", section: "inclusion" })}
              className={rowCls(isSelected({ kind: "criteria", section: "inclusion" }))}
            >
              <span className="truncate">入选标准 ({incItems.length})</span>
              <ProgressDot done={incDone} total={Math.max(incItems.length, 1)} />
            </button>
            <button
              type="button"
              onClick={() => onSelectNode({ kind: "criteria", section: "exclusion" })}
              className={rowCls(isSelected({ kind: "criteria", section: "exclusion" }))}
            >
              <span className="truncate">排除标准 ({excItems.length})</span>
              <ProgressDot done={excDone} total={Math.max(excItems.length, 1)} />
            </button>
          </div>
        )}
      </div>

      {/* Folder 2: Uploaded Clinical Documents */}
      <div className="mt-1">
        <div className="flex items-center justify-between pr-2.5">
          <button
            type="button"
            onClick={() => setDocsOpen((p) => !p)}
            className="flex min-w-0 flex-1 cursor-pointer items-center justify-between px-3 py-2 text-left text-[12.5px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-surface)]/70"
          >
            <span className="flex items-center gap-1.5 truncate">
              <span className="text-[10px] text-[var(--ink-muted)]">{docsOpen ? "▾" : "▸"}</span>
              <span>上传临床材料 ({caseDetail.documents.length})</span>
            </span>
          </button>
          <div className="flex shrink-0 items-center gap-1.5">
            {onTriggerUpload && (
              <button
                type="button"
                disabled={uploading}
                onClick={onTriggerUpload}
                className="cursor-pointer rounded bg-[var(--brand-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--brand)] hover:bg-[var(--brand)] hover:text-white disabled:opacity-50"
                title="向当前受试者补充上传 PDF/图片/病历材料"
              >
                {uploading ? "上传中…" : "+ 补传"}
              </button>
            )}
            <ProgressDot done={caseDetail.valid_pages} total={caseDetail.total_pages} />
          </div>
        </div>

        {docsOpen && (
          <div className="pl-4">
            {caseDetail.documents.map((doc) => {
              const isFailed = doc.parse_status === "failed";
              const isParsing =
                doc.parse_status === "parsing" ||
                doc.parse_status === "uploading" ||
                doc.parse_status === "verifying";
              const isCancelled = doc.parse_status === "cancelled";
              return (
                <button
                  key={doc.id}
                  type="button"
                  onClick={() => onSelectNode({ kind: "document", docId: doc.id })}
                  className={rowCls(isSelected({ kind: "document", docId: doc.id }))}
                  title={
                    isFailed && doc.error_message
                      ? `${doc.original_filename}（解析失败：${doc.error_message}）`
                      : doc.original_filename
                  }
                >
                  <span className="truncate">{doc.original_filename}</span>
                  <span className="font-mono-num flex shrink-0 items-center gap-1.5 text-[11px] text-[var(--ink-muted)]">
                    {isFailed ? (
                      <span className="rounded bg-[var(--fail-bg)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--fail-ink)]">
                        失败
                      </span>
                    ) : isParsing ? (
                      <span className="rounded bg-[var(--brand-soft)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--brand)]">
                        解析中
                      </span>
                    ) : isCancelled ? (
                      <span className="rounded bg-[var(--warn-bg)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--warn-ink)]">
                        已取消
                      </span>
                    ) : (
                      <>
                        <span>{doc.valid_page_count}p</span>
                        <ProgressDot done={doc.valid_page_count} total={doc.page_count} />
                      </>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Folder 3: Source Discrepancies & Queries */}
      <div className="mt-1 border-t border-[var(--border-subtle)] pt-1">
        <button
          type="button"
          onClick={() => selectAndClose({ kind: "queries" })}
          className={rowCls(isSelected({ kind: "queries" }))}
        >
          <span className="truncate">通用表单 · 质疑与矛盾</span>
          <QueryStatusDot count={queryCount} alertLevel={caseDetail.identity_alert_level} />
        </button>
      </div>
      </aside>
    </>
  );
}
