"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { DownloadIcon } from "@/components/ui/icons";
import { ApiError } from "@/lib/api-client";
import { downloadCaseReportApi } from "@/lib/api-reports";
import { buildStudyHref } from "@/lib/portal-context";

interface ReportDownloadMenuProps {
  caseId: string;
  studyId?: string;
  screeningId: string;
  runId: string | null;
  runNumber: number | null;
  disabled: boolean;
  disabledReason?: string;
  onSuccess: (msg: string) => void;
  onError: (msg: string) => void;
}

export function ReportDownloadMenu({
  caseId,
  studyId,
  screeningId,
  runId,
  runNumber,
  disabled,
  disabledReason,
  onSuccess,
  onError,
}: ReportDownloadMenuProps) {
  const [open, setOpen] = useState(false);
  const [exporting, setExporting] = useState<"pdf" | "markdown" | "json" | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onOutside);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onOutside);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const handleDownload = async (format: "pdf" | "markdown" | "json") => {
    if (!runId || exporting !== null) return;
    setOpen(false);
    setExporting(format);
    try {
      const ext = format === "markdown" ? "md" : format;
      const runTag = runNumber ? `Run-v${runNumber}` : "latest";
      const fallback = `${screeningId}-${runTag}-筛选期入选评估.${ext}`;
      const res = await downloadCaseReportApi(caseId, format, fallback, runId);
      onSuccess(
        `已下载审核报告 ${res.filename}（格式：${format.toUpperCase()}，已记录审计日志）`,
      );
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "下载审核报告失败，请稍后重试");
    } finally {
      setExporting(null);
    }
  };

  return (
    <div ref={containerRef} className="relative inline-flex">
      <Button
        variant="secondary"
        size="sm"
        disabled={disabled || exporting !== null}
        title={disabled ? disabledReason : "下载筛选期入选评估报告（支持 PDF / Markdown / JSON）"}
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <DownloadIcon />
        {exporting ? (
          "导出中…"
        ) : (
          <>
            <span className="hidden md:inline">下载审核报告</span>
            <span className="md:hidden">报告</span>
            <span className="text-[10px] text-[var(--ink-muted)]">▾</span>
          </>
        )}
      </Button>

      {open && !disabled && (
        <div
          role="menu"
          className="absolute top-full right-0 z-40 mt-1.5 w-52 overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] py-1 text-[12px] shadow-[var(--shadow-sheet)]"
        >
          <div className="border-b border-[var(--border-subtle)] px-3 py-1.5 text-[11px] font-semibold text-[var(--ink-muted)]">
            筛选期入选评估（脱敏版）
          </div>
          <button
            type="button"
            role="menuitem"
            onClick={() => void handleDownload("pdf")}
            className="flex w-full cursor-pointer items-center justify-between px-3 py-2 text-left font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--brand)]"
          >
            <span>下载 PDF 报告</span>
            <span className="font-mono-num text-[10.5px] text-[var(--ink-muted)]">.pdf</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => void handleDownload("markdown")}
            className="flex w-full cursor-pointer items-center justify-between px-3 py-2 text-left font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--brand)]"
          >
            <span>下载 Markdown 报告</span>
            <span className="font-mono-num text-[10.5px] text-[var(--ink-muted)]">.md</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => void handleDownload("json")}
            className="flex w-full cursor-pointer items-center justify-between px-3 py-2 text-left font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--brand)]"
          >
            <span>下载 JSON 数据</span>
            <span className="font-mono-num text-[10.5px] text-[var(--ink-muted)]">.json</span>
          </button>
          <div className="my-1 border-t border-[var(--border-subtle)]" />
          <Link
            href={buildStudyHref("/reports", studyId, { case: screeningId })}
            onClick={() => setOpen(false)}
            className="flex w-full items-center justify-between px-3 py-1.5 text-left font-semibold text-[var(--brand)] hover:bg-[var(--bg-toolbar)]"
          >
            <span>在线预览完整报告</span>
            <span>→</span>
          </Link>
        </div>
      )}
    </div>
  );
}
