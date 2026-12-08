"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { ImpactBadge, type EligibilityImpact } from "@/components/ui/status-badge";
import type { ApiCaseDetail } from "@/lib/api-cases";
import type {
  ApiAssessmentRunDetail,
  ApiCaseQuery,
  ApiCriterionAssessment,
} from "@/lib/api-runs";

const OVERRIDE_OPTIONS: Array<{ value: EligibilityImpact; label: string }> = [
  { value: "eligible_pass", label: "符合入选" },
  { value: "ineligible_fail", label: "不符合入选" },
  { value: "exclusion_cleared", label: "未触发排除" },
  { value: "excluded_fail", label: "触发排除" },
  { value: "uncertain", label: "待人工确认" },
  { value: "pending_pi_confirmation", label: "未见阳性记录（待PI问诊确认）" },
  { value: "insufficient", label: "信息不足" },
  { value: "not_applicable", label: "不适用" },
];

interface CriteriaPanelProps {
  section: "all" | "inclusion" | "exclusion";
  activeRun: ApiAssessmentRunDetail | null;
  runningAi: boolean;
  runDisabled: boolean;
  runDisabledReason?: string;
  hasPendingDocs: boolean;
  onStartRun: () => void;
  onJumpEvidence: (docId: string, page: number) => void;
  onSaveOverride: (
    row: ApiCriterionAssessment,
    verdict: EligibilityImpact,
    note: string,
  ) => Promise<boolean>;
}

export function CriteriaPanel({
  section,
  activeRun,
  runningAi,
  runDisabled,
  runDisabledReason,
  hasPendingDocs,
  onStartRun,
  onJumpEvidence,
  onSaveOverride,
}: CriteriaPanelProps) {
  const [editingCode, setEditingCode] = useState<string | null>(null);
  const [editVerdict, setEditVerdict] = useState<EligibilityImpact>("exclusion_cleared");
  const [editNote, setEditNote] = useState("");
  const [savingOverride, setSavingOverride] = useState(false);

  const filtered = (activeRun?.criteria_assessments ?? []).filter(
    (c) => section === "all" || c.criterion_type === section,
  );

  const handleSave = async (row: ApiCriterionAssessment) => {
    setSavingOverride(true);
    try {
      const ok = await onSaveOverride(row, editVerdict, editNote);
      if (ok) {
        setEditingCode(null);
        setEditNote("");
      }
    } finally {
      setSavingOverride(false);
    }
  };

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-[16px] font-bold text-[var(--ink-primary)]">
          {section === "inclusion"
            ? "入选标准评估"
            : section === "exclusion"
              ? "排除标准评估"
              : "筛选期入排评估"}
        </h2>
        <span className="text-[12px] text-[var(--ink-muted)]">共 {filtered.length} 条</span>
      </div>

      {!activeRun ? (
        <div className="rounded-[var(--radius-md)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-toolbar)] p-8 text-center">
          <div className="text-[14px] font-semibold text-[var(--ink-primary)]">尚未执行入排评估</div>
          <p className="mt-1 text-[12px] text-[var(--ink-muted)]">
            点击发起审核将按已发布锁定标准运行原生两阶段引擎
          </p>
          <Button
            variant="primary"
            size="sm"
            className="mt-3"
            disabled={runDisabled}
            title={runDisabledReason}
            onClick={onStartRun}
          >
            {runningAi
              ? "正在执行审核…"
              : hasPendingDocs
                ? "材料解析中，暂不可发起审核"
                : "立即发起 Run v1 入排审核"}
          </Button>
          {runDisabledReason && !runningAi && (
            <p className="mt-2 text-[11.5px] text-[var(--warn-ink)]">{runDisabledReason}</p>
          )}
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((row) => {
            const isEditing = editingCode === row.criterion_code;
            return (
              <div key={row.id} className="rounded-[var(--radius-md)] border border-[var(--border)] p-3.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono-num text-[12px] font-bold text-[var(--brand)]">
                        {row.criterion_code}
                      </span>
                      <span className="text-[13px] font-semibold text-[var(--ink-primary)]">
                        {row.criterion_text}
                      </span>
                      {row.needs_re_review && (
                        <span className="rounded bg-[var(--warn-bg)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--warn-ink)]">
                          需重审
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-[12px] text-[var(--ink-secondary)]">{row.reasoning}</p>
                    {row.human_note && (
                      <div className="mt-1 rounded bg-[var(--bg-toolbar)] px-2.5 py-1 text-[11.5px] text-[var(--ink-primary)]">
                        人工复核（{row.human_reviewer_name}）：{row.human_note}
                      </div>
                    )}
                    {row.evidences.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {row.evidences.map((ev, idx) => (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => onJumpEvidence(ev.document_id, ev.page)}
                            className="font-mono-num cursor-pointer rounded border border-[var(--brand)]/30 bg-[var(--brand-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--brand)] hover:bg-[var(--brand)] hover:text-white"
                          >
                            {ev.file_name.slice(0, 16)} · P{ev.page}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1.5">
                    <ImpactBadge impact={row.effective_impact} />
                    <button
                      type="button"
                      onClick={() => {
                        setEditingCode(isEditing ? null : row.criterion_code);
                        setEditVerdict(row.effective_impact);
                        setEditNote(row.human_note ?? "");
                      }}
                      className="cursor-pointer text-[11.5px] font-semibold text-[var(--brand)] hover:underline"
                    >
                      {isEditing ? "收起" : "改判/批注"}
                    </button>
                  </div>
                </div>
                {isEditing && (
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-[var(--border-subtle)] pt-2.5 text-[12px]">
                    <select
                      value={editVerdict}
                      onChange={(e) => setEditVerdict(e.target.value as EligibilityImpact)}
                      className="h-8 rounded border border-[var(--border-strong)] px-2"
                    >
                      {OVERRIDE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={editNote}
                      onChange={(e) => setEditNote(e.target.value)}
                      placeholder="填写复核/改判医学依据（必填，记入审计）"
                      className="h-8 min-w-[200px] flex-1 rounded border border-[var(--border-strong)] px-2.5"
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={savingOverride}
                      onClick={() => void handleSave(row)}
                    >
                      保存
                    </Button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

interface QueriesPanelProps {
  caseDetail: ApiCaseDetail;
  queries: ApiCaseQuery[];
  onAddQuery: (text: string) => Promise<void>;
  onRevokeQuery: (queryId: string) => Promise<void>;
}

export function QueriesPanel({
  caseDetail,
  queries,
  onAddQuery,
  onRevokeQuery,
}: QueriesPanelProps) {
  const [newQueryText, setNewQueryText] = useState("");

  const submit = async () => {
    if (newQueryText.trim().length < 2) return;
    await onAddQuery(newQueryText.trim());
    setNewQueryText("");
  };

  return (
    <div className="max-w-[780px] text-[12.5px]">
      <h2 className="text-[16px] font-bold text-[var(--ink-primary)]">源文档质疑与矛盾清单</h2>
      {caseDetail.identity_discrepancies.length > 0 && (
        <div className="mt-3 rounded-[var(--radius-md)] border border-[var(--alert-border)] bg-[var(--alert-bg)] px-3.5 py-2.5 text-[var(--alert-ink)]">
          <div className="font-bold">系统自动检出的源文档口径提示</div>
          {caseDetail.identity_discrepancies.map((d, i) => (
            <div key={i} className="mt-1">
              · {d.message}
            </div>
          ))}
        </div>
      )}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <input
          type="text"
          value={newQueryText}
          onChange={(e) => setNewQueryText(e.target.value)}
          placeholder="输入源文档笔误、缺失参考范围或待研究者澄清的问题…"
          className="h-9 min-w-0 flex-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] px-3"
        />
        <Button variant="primary" size="sm" onClick={() => void submit()}>
          发起质疑
        </Button>
      </div>
      <div className="mt-3 space-y-2">
        {queries.length === 0 ? (
          <div className="py-8 text-center text-[var(--ink-muted)]">暂无未关闭质疑</div>
        ) : (
          queries.map((q) => (
            <div
              key={q.id}
              className="flex items-center justify-between rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] px-3.5 py-2.5"
            >
              <span>
                <strong className="font-mono-num text-[var(--brand)]">{q.query_code}</strong>{" "}
                {q.text}
              </span>
              <button
                type="button"
                onClick={() => void onRevokeQuery(q.id)}
                className="cursor-pointer text-[var(--fail-ink)] hover:underline"
              >
                撤销
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

interface SubjectInfoPanelProps {
  caseDetail: ApiCaseDetail;
  activeRun: ApiAssessmentRunDetail | null;
  runningAi: boolean;
  runDisabled: boolean;
  runDisabledReason?: string;
  hasPendingDocs: boolean;
  uploading: boolean;
  retryingDocId: string | null;
  onStartRun: () => void;
  onTriggerUpload: () => void;
  onRetryDoc: (docId: string) => void;
}

export function SubjectInfoPanel({
  caseDetail,
  activeRun,
  runningAi,
  runDisabled,
  runDisabledReason,
  hasPendingDocs,
  uploading,
  retryingDocId,
  onStartRun,
  onTriggerUpload,
  onRetryDoc,
}: SubjectInfoPanelProps) {
  const [guideOpen, setGuideOpen] = useState(false);
  const failedDocs = caseDetail.documents.filter((d) => d.parse_status === "failed");

  return (
    <div className="max-w-[780px]">
      <h2 className="text-[16px] font-bold text-[var(--ink-primary)]">受试者信息</h2>
      <button
        type="button"
        onClick={() => setGuideOpen((p) => !p)}
        className="mt-1 cursor-pointer text-[12px] text-[var(--ink-muted)] hover:text-[var(--brand)]"
      >
        核查指南 ({caseDetail.identity_discrepancies.length}) {guideOpen ? "▴" : "▾"}
      </button>
      {guideOpen && (
        <div className="mt-2 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] px-3.5 py-2.5 text-[12px] text-[var(--ink-secondary)]">
          所有临床资料均按受试者筛选号归档并经 PII 脱敏网关处理；点击左侧「筛选期入排评估」或「上传临床材料」即可查看逐条核查结果与页级原文。
        </div>
      )}

      {failedDocs.length > 0 && (
        <div className="mt-4 rounded-[var(--radius-md)] border border-[var(--fail-border)] bg-[var(--fail-bg)] px-4 py-3 text-[12.5px] text-[var(--fail-ink)]">
          <div className="font-bold">
            有 {failedDocs.length} 份文档解析失败，可直接一键重试（无需重传）
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            {failedDocs.map((d) => (
              <Button
                key={d.id}
                variant="secondary"
                size="sm"
                disabled={retryingDocId === d.id}
                onClick={() => onRetryDoc(d.id)}
              >
                {retryingDocId === d.id ? "重试中…" : `重试：${d.original_filename.slice(0, 20)}`}
              </Button>
            ))}
          </div>
        </div>
      )}

      <dl className="mt-6 divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)] text-[13px]">
        {[
          ["受试者筛选号", caseDetail.screening_id],
          ["所属研究中心", `[${caseDetail.site_code}] ${caseDetail.site_name}`],
          [
            "人口学派生特征",
            `${caseDetail.derived_sex || "已解析"} · ${caseDetail.derived_age_label || "待核对人口学"}`,
          ],
          ["ICF 知情同意日期", caseDetail.icf_date ?? "未填写"],
          ["筛选基准日期", caseDetail.screening_date],
          [
            "上传与质检统计",
            `${caseDetail.document_count} 份文件 · 有效 ${caseDetail.valid_pages}/${caseDetail.total_pages} 页（滤除 ${caseDetail.filtered_pages} 页）`,
          ],
          [
            "当前审核轮次",
            activeRun
              ? `Run v${activeRun.run_number} · ${activeRun.criteria_version_label}（${activeRun.overall_conclusion}）`
              : "尚未发起 AI 入排审核",
          ],
        ].map(([k, v]) => (
          <div
            key={k}
            className="grid grid-cols-1 gap-0.5 py-2.5 sm:grid-cols-[200px_1fr] sm:items-center sm:py-3.5"
          >
            <dt className="text-[12px] text-[var(--ink-secondary)] sm:text-[13px]">{k}</dt>
            <dd className="font-mono-num break-words font-medium text-[var(--ink-primary)]">{v}</dd>
          </div>
        ))}
      </dl>

      {!activeRun && (
        <div className="mt-6 space-y-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <Button
              variant="primary"
              size="md"
              disabled={runDisabled}
              title={runDisabledReason}
              onClick={onStartRun}
            >
              {runningAi
                ? "正在执行审核…"
                : hasPendingDocs
                  ? "材料解析中，暂不可发起审核"
                  : "立即发起 Run v1 入排审核"}
            </Button>
            <Button variant="secondary" size="md" disabled={uploading} onClick={onTriggerUpload}>
              {uploading ? "正在上传…" : "补充上传临床材料"}
            </Button>
          </div>
          {runDisabledReason && !runningAi && (
            <p className="text-[12px] text-[var(--warn-ink)]">{runDisabledReason}</p>
          )}
        </div>
      )}
    </div>
  );
}
