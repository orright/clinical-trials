"use client";

import { useRef, type DragEvent } from "react";

import { Button } from "@/components/ui/button";
import { CaseStateBadge, type CaseWorkflowState } from "@/components/ui/status-badge";
import type { ApiSite } from "@/lib/api-client";

interface UploadDrawerProps {
  open: boolean;
  onClose: () => void;
  liveMode: boolean;
  sites: ApiSite[];
  selectedSiteId: string;
  onSiteChange: (siteId: string) => void;
  screeningId: string;
  onScreeningIdChange: (v: string) => void;
  icfDate: string;
  onIcfDateChange: (v: string) => void;
  screeningDate: string;
  onScreeningDateChange: (v: string) => void;
  selectedFiles: File[];
  onFilesChange: (files: File[]) => void;
  submitting: boolean;
  uploadProgress: string | null;
  error: string | null;
  feedback: string | null;
  onSubmit: () => void;
}

export function CaseUploadDrawer({
  open,
  onClose,
  liveMode,
  sites,
  selectedSiteId,
  onSiteChange,
  screeningId,
  onScreeningIdChange,
  icfDate,
  onIcfDateChange,
  screeningDate,
  onScreeningDateChange,
  selectedFiles,
  onFilesChange,
  submitting,
  uploadProgress,
  error,
  feedback,
  onSubmit,
}: UploadDrawerProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  if (!open) return null;

  const appendFiles = (incoming: FileList | null) => {
    if (!incoming || incoming.length === 0) return;
    const next = [...selectedFiles];
    for (const f of Array.from(incoming)) {
      if (!next.some((x) => x.name === f.name && x.size === f.size)) {
        next.push(f);
      }
    }
    onFilesChange(next);
  };

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    appendFiles(e.dataTransfer.files);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/45 backdrop-blur-[1px] lg:static lg:inset-auto lg:z-auto lg:block lg:bg-transparent lg:backdrop-blur-none"
      onClick={(e) => {
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
    >
      <aside className="flex h-full w-full max-w-[420px] shrink-0 flex-col gap-4 border-l border-[var(--border)] bg-[var(--bg-surface)] p-4 shadow-xl lg:w-[380px] lg:p-5 lg:shadow-none">
      <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
        <div>
          <h2 className="text-[14px] font-bold text-[var(--ink-primary)]">
            新建受试者案例并上传资料
          </h2>
          <p className="mt-0.5 text-[12px] text-[var(--ink-muted)]">
            严禁以真实姓名建档，仅填筛选号与锚点日期
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClose}>
          关闭
        </Button>
      </div>

      <div className="space-y-3 overflow-y-auto text-[12px]">
        {liveMode && sites.length > 0 && (
          <label className="block">
            <span className="font-semibold text-[var(--ink-primary)]">所属研究中心 *</span>
            <select
              value={selectedSiteId}
              onChange={(e) => onSiteChange(e.target.value)}
              className="mt-1 h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[13px]"
            >
              {sites.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code} · {s.name}
                </option>
              ))}
            </select>
          </label>
        )}

        <label className="block">
          <span className="font-semibold text-[var(--ink-primary)]">受试者筛选号 *</span>
          <input
            type="text"
            value={screeningId}
            onChange={(e) => onScreeningIdChange(e.target.value)}
            placeholder="例如 S02-0150"
            className="font-mono-num mt-1 h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] px-3 text-[13px]"
          />
        </label>

        <div className="grid grid-cols-2 gap-2.5">
          <label className="block">
            <span className="font-semibold text-[var(--ink-primary)]">ICF 签署日期</span>
            <input
              type="date"
              value={icfDate}
              onChange={(e) => onIcfDateChange(e.target.value)}
              className="font-mono-num mt-1 h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] px-2.5 text-[12px]"
            />
          </label>
          <label className="block">
            <span className="font-semibold text-[var(--ink-primary)]">筛选基准日期 *</span>
            <input
              type="date"
              value={screeningDate}
              onChange={(e) => onScreeningDateChange(e.target.value)}
              className="font-mono-num mt-1 h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] px-2.5 text-[12px]"
            />
          </label>
        </div>

        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          onClick={() => inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
          }}
          className="cursor-pointer rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-toolbar)] p-4 text-center transition-colors hover:border-[var(--brand)]"
        >
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".pdf,.jpg,.jpeg,.png,.webp,.docx,.txt"
            className="hidden"
            onChange={(e) => appendFiles(e.target.files)}
          />
          <div className="font-semibold text-[var(--ink-primary)]">
            点击或拖拽病历 PDF / 化验单 / 医嘱单
          </div>
          <p className="mt-1 text-[12px] text-[var(--ink-muted)]">
            支持 PDF / JPG / PNG / WEBP / DOCX / TXT（≤ 50MB），自动魔数校验、剥离 EXIF、滤除废页并脱敏
          </p>
        </div>

        {selectedFiles.length > 0 && (
          <div className="space-y-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)] p-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-[var(--ink-secondary)]">
              <span>待上传文件（{selectedFiles.length} 份）</span>
              <button
                type="button"
                onClick={() => onFilesChange([])}
                className="cursor-pointer text-[var(--brand)] hover:underline"
              >
                清空
              </button>
            </div>
            {selectedFiles.map((file, idx) => (
              <div
                key={`${file.name}-${idx}`}
                className="flex items-center justify-between gap-2 rounded bg-[var(--bg-surface)] px-2 py-1 text-[11.5px]"
              >
                <span className="truncate font-medium text-[var(--ink-primary)]">{file.name}</span>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="font-mono-num text-[var(--ink-muted)]">
                    {(file.size / 1024).toFixed(0)} KB
                  </span>
                  <button
                    type="button"
                    onClick={() => onFilesChange(selectedFiles.filter((_, i) => i !== idx))}
                    className="cursor-pointer text-[var(--fail-ink)] hover:underline"
                  >
                    移除
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {uploadProgress && (
          <div className="rounded-[var(--radius-md)] bg-[var(--brand-soft)] px-3 py-2 font-medium text-[var(--brand)]">
            {uploadProgress}
          </div>
        )}

        {error && (
          <div className="rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-3 py-2 font-semibold text-[var(--fail-ink)]">
            {error}
          </div>
        )}

        {feedback && (
          <div className="rounded-[var(--radius-md)] bg-[var(--pass-bg)] px-3 py-2 font-medium text-[var(--pass-ink)]">
            {feedback}
          </div>
        )}
      </div>

      <div className="mt-auto flex items-center justify-end gap-2 border-t border-[var(--border)] pt-3">
        <Button variant="secondary" size="md" onClick={onClose} disabled={submitting}>
          取消
        </Button>
        <Button variant="primary" size="md" onClick={onSubmit} disabled={submitting}>
          {submitting
            ? "处理中…"
            : selectedFiles.length > 0
              ? `建档并上传 (${selectedFiles.length})`
              : "创建并加入队列"}
        </Button>
      </div>
      </aside>
    </div>
  );
}

interface DeleteCaseModalProps {
  caseId: string;
  subtitle: string;
  workflowState: CaseWorkflowState;
  liveMode: boolean;
  reason: string;
  onReasonChange: (v: string) => void;
  deleting: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function DeleteCaseConfirmModal({
  caseId,
  subtitle,
  workflowState,
  liveMode,
  reason,
  onReasonChange,
  deleting,
  onCancel,
  onConfirm,
}: DeleteCaseModalProps) {
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="delete-case-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-[2px]"
    >
      <div className="w-full max-w-[420px] overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-[var(--shadow-sheet)]">
        <div className="border-b border-[var(--border)] px-5 py-4">
          <h2 id="delete-case-title" className="text-[15px] font-bold text-[var(--ink-primary)]">
            {liveMode ? "确认两阶段彻底删除受试者档案" : "确认移除受试者筛查档案"}
          </h2>
          <p className="mt-1 text-[12px] text-[var(--ink-secondary)]">
            将移除{" "}
            <span className="font-mono-num font-bold text-[var(--ink-primary)]">{caseId}</span>（
            {subtitle}）
            {liveMode
              ? "，同步清零对象存储原件与加密 PII 映射表，并写入只追加删除回执审计日志。"
              : "，移除操作会自动写入审计留痕。"}
          </p>
        </div>

        <div className="space-y-3 px-5 py-4 text-[12px]">
          <div className="flex items-center justify-between rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] px-3 py-2">
            <span className="text-[var(--ink-secondary)]">
              筛选号 <strong className="font-mono-num text-[var(--ink-primary)]">{caseId}</strong>
            </span>
            <CaseStateBadge state={workflowState} />
          </div>

          <label className="block">
            <span className="font-semibold text-[var(--ink-primary)]">删除原因（可选）</span>
            <input
              type="text"
              value={reason}
              onChange={(e) => onReasonChange(e.target.value)}
              placeholder="例如：重复建档、筛选编号录入有误或测试样例清理"
              className="mt-1 h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 text-[13px] text-[var(--ink-primary)]"
            />
          </label>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-5 py-3">
          <Button variant="secondary" size="sm" onClick={onCancel} disabled={deleting}>
            取消
          </Button>
          <button
            type="button"
            disabled={deleting}
            onClick={onConfirm}
            className="inline-flex h-8 cursor-pointer items-center justify-center rounded-[var(--radius-md)] bg-[var(--fail-ink)] px-3.5 text-[12px] font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {deleting ? "正在清零…" : "确认删除"}
          </button>
        </div>
      </div>
    </div>
  );
}
