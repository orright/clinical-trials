"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { ApiCriteriaDocxParseResult } from "@/lib/api-client";

const VERSION_SOURCE_LABELS: Record<string, string> = {
  body: "正文自动识别",
  header: "页眉自动识别",
  filename: "文件名自动识别",
  footer: "页脚自动识别",
};

export const CRITERIA_POLICY_LABELS: Record<string, string> = {
  must_have_objective_record: "必须有客观检验/影像记录",
  negative_if_unmentioned_pending_pi: "未见阳性记录（待 PI 问诊确认）",
  conditional_by_demographics: "按人口学条件适用",
};

type PreviewFilter = "all" | "inclusion" | "exclusion";

export function CriteriaDocxPreview({
  parsed,
  versionLabel,
  autoPublish,
  importing,
  onVersionLabelChange,
  onAutoPublishChange,
  onReselect,
  onCancel,
  onConfirm,
}: {
  parsed: ApiCriteriaDocxParseResult;
  versionLabel: string;
  autoPublish: boolean;
  importing: boolean;
  onVersionLabelChange: (val: string) => void;
  onAutoPublishChange: (checked: boolean) => void;
  onReselect: () => void;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const [previewFilter, setPreviewFilter] = useState<PreviewFilter>("all");
  const previewItems =
    previewFilter === "all"
      ? parsed.criteria
      : parsed.criteria.filter((item) => item.criterion_type === previewFilter);

  return (
    <div className="space-y-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-white p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border-subtle)] pb-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[11.5px] font-semibold text-[var(--brand)]">
              解析预览
            </span>
            <span className="truncate text-[12.5px] font-bold text-[var(--ink-primary)]">
              {parsed.filename}
            </span>
            {parsed.form_title && (
              <span className="text-[11.5px] text-[var(--ink-muted)]">· {parsed.form_title}</span>
            )}
          </div>
          {parsed.document_meta.study_name && (
            <p className="line-clamp-1 text-[11.5px] text-[var(--ink-secondary)]">
              文档项目：{parsed.document_meta.study_name}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5 text-[11.5px]">
            <span className="rounded bg-[var(--pass-bg)] px-2 py-0.5 font-semibold text-[var(--pass-ink)]">
              入选标准 {parsed.summary.inclusion_count} 条
            </span>
            <span className="rounded bg-[var(--fail-bg)] px-2 py-0.5 font-semibold text-[var(--fail-ink)]">
              排除标准 {parsed.summary.exclusion_count} 条
            </span>
            <span className="rounded bg-[var(--bg-toolbar)] px-2 py-0.5 font-medium text-[var(--ink-secondary)]">
              合计 {parsed.summary.total_count} 条
            </span>
            {parsed.document_meta.template_version && (
              <span className="font-mono-num rounded bg-[var(--bg-toolbar)] px-2 py-0.5 text-[var(--ink-muted)]">
                表单模板 {parsed.document_meta.template_version}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-col items-end gap-1">
          <label className="flex items-center gap-2 text-[12px]">
            <span className="font-semibold text-[var(--ink-secondary)]">方案版本号 *</span>
            <input
              type="text"
              value={versionLabel}
              onChange={(e) => onVersionLabelChange(e.target.value)}
              placeholder="如 V2.1"
              className="font-mono-num h-8 w-32 rounded border border-[var(--border-strong)] bg-white px-2 text-[12px] font-semibold"
            />
          </label>
          <span className="text-[11px] text-[var(--ink-muted)]">
            {parsed.detected_version_label && parsed.version_source
              ? `已从${VERSION_SOURCE_LABELS[parsed.version_source] ?? "文档"}提取：${parsed.detected_version_label}`
              : "未自动识别版本号，请确认或手动填写"}
          </span>
        </div>
      </div>

      {parsed.warnings.length > 0 && (
        <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-[11.5px] text-amber-900">
          <div className="font-semibold">
            解析提示（{parsed.warnings.length} 条，建议确认后再导入）：
          </div>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {parsed.warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded border border-[var(--border)] bg-[var(--bg-toolbar)] p-0.5 text-[11.5px]">
          {(
            [
              ["all", `全部 (${parsed.summary.total_count})`],
              ["inclusion", `入选 (${parsed.summary.inclusion_count})`],
              ["exclusion", `排除 (${parsed.summary.exclusion_count})`],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              type="button"
              onClick={() => setPreviewFilter(k)}
              className={`cursor-pointer rounded px-2 py-0.5 font-medium ${
                previewFilter === k
                  ? "bg-[var(--brand)] text-white"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <Button variant="ghost" size="sm" disabled={importing} onClick={onReselect}>
          重新选择 Word 文件
        </Button>
      </div>

      <div className="max-h-72 overflow-auto rounded border border-[var(--border)]">
        <table className="w-full min-w-[540px] border-collapse text-left text-[12px]">
          <thead className="sticky top-0 bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
            <tr className="border-b border-[var(--border)]">
              <th className="w-20 whitespace-nowrap px-3 py-2 font-semibold">编号</th>
              <th className="w-16 whitespace-nowrap px-3 py-2 font-semibold">类型</th>
              <th className="px-3 py-2 font-semibold">识别条文与核查备注</th>
              <th className="w-44 whitespace-nowrap px-3 py-2 font-semibold">默认证据策略</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {previewItems.map((item) => (
              <tr key={item.code}>
                <td className="font-mono-num whitespace-nowrap px-3 py-2 font-bold text-[var(--brand)]">
                  {item.code}
                </td>
                <td className="whitespace-nowrap px-3 py-2">
                  <span
                    className={`inline-block rounded px-1.5 py-0.5 text-[10.5px] font-semibold ${
                      item.criterion_type === "inclusion"
                        ? "bg-[var(--pass-bg)] text-[var(--pass-ink)]"
                        : "bg-[var(--fail-bg)] text-[var(--fail-ink)]"
                    }`}
                  >
                    {item.criterion_type === "inclusion" ? "入选" : "排除"}
                  </span>
                </td>
                <td className="px-3 py-2 text-[var(--ink-primary)]">
                  <div className="whitespace-pre-line">{item.text}</div>
                  {item.note && (
                    <div className="mt-1 text-[11px] text-[var(--ink-muted)]">
                      核查备注：{item.note}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2 text-[11px] text-[var(--ink-secondary)]">
                  {CRITERIA_POLICY_LABELS[item.evidence_policy] ?? item.evidence_policy}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <label className="inline-flex cursor-pointer items-center gap-2 text-[12px] text-[var(--ink-secondary)]">
          <input
            type="checkbox"
            checked={autoPublish}
            onChange={(e) => onAutoPublishChange(e.target.checked)}
          />
          <span>导入后直接发布为不可变锁定版本（默认存为草稿便于复核）</span>
        </label>
        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" disabled={importing} onClick={onCancel}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={importing || !versionLabel.trim()}
            onClick={onConfirm}
          >
            {importing ? "导入中…" : autoPublish ? "确认导入并发布" : "确认导入草稿"}
          </Button>
        </div>
      </div>
    </div>
  );
}
