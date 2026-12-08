"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  ImpactBadge,
  type EligibilityImpact,
} from "@/components/ui/status-badge";
import type { DiscrepancyQuery } from "@/lib/clinical-store";
import type { CriterionRow, DocTabKey } from "@/lib/mock-clinical-data";

interface AuditTableProps {
  rows: CriterionRow[];
  activeCode: string;
  queries: DiscrepancyQuery[];
  onSelectRow: (code: string, doc: DocTabKey, page: string) => void;
  onSaveOverride: (code: string, impact: EligibilityImpact, note: string) => void;
  onCreateQuery: (text: string) => void;
  onRemoveQuery: (queryId: string) => void;
}

const DEFAULT_DISCREPANCY_TEXT =
  "病程 P14 误写“2岁女童”（其余 6 份化验单及 ICF 为男）；外送 G-6-PD 报告年龄记“3岁”，请研究者核实更正。";

const INCLUSION_OPTIONS: Array<{ value: EligibilityImpact; label: string }> = [
  { value: "eligible_pass", label: "确认：符合入选" },
  { value: "ineligible_fail", label: "改判：不符合入选" },
  { value: "uncertain", label: "保持：待人工确认" },
  { value: "insufficient", label: "标为：信息不足" },
];

const EXCLUSION_OPTIONS: Array<{ value: EligibilityImpact; label: string }> = [
  { value: "exclusion_cleared", label: "改判：未触发排除" },
  { value: "excluded_fail", label: "改判：触发排除" },
  { value: "uncertain", label: "保持：待人工确认" },
  { value: "pending_pi_confirmation", label: "标为：待PI问诊确认" },
  { value: "not_applicable", label: "标为：不适用" },
];

export function AuditTable({
  rows,
  activeCode,
  queries,
  onSelectRow,
  onSaveOverride,
  onCreateQuery,
  onRemoveQuery,
}: AuditTableProps) {
  const [sortMode, setSortMode] = useState<"risk" | "protocol">("risk");
  const [queryDrawerOpen, setQueryDrawerOpen] = useState(false);

  const activeRow = rows.find((r) => r.code === activeCode) ?? rows[0];

  const [selectedVerdict, setSelectedVerdict] = useState<EligibilityImpact>(
    activeRow.impact === "uncertain" ? "exclusion_cleared" : activeRow.impact,
  );
  const [note, setNote] = useState(activeRow.defaultOverrideNote ?? "");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const orderedRows =
    sortMode === "protocol"
      ? [...rows].sort((a, b) => a.sortOrder - b.sortOrder)
      : [...rows].sort((a, b) => {
          const score = (r: CriterionRow) =>
            r.impact === "uncertain" || r.impact === "excluded_fail" ? 0 : 1;
          return score(a) - score(b) || a.sortOrder - b.sortOrder;
        });

  const handleRowClick = (row: CriterionRow) => {
    onSelectRow(row.code, row.targetDoc, row.targetPage);
    if (row.type === "inclusion") {
      setSelectedVerdict(row.impact === "uncertain" ? "eligible_pass" : row.impact);
    } else {
      setSelectedVerdict(row.impact === "uncertain" ? "exclusion_cleared" : row.impact);
    }
    setNote(row.defaultOverrideNote ?? "");
    setSavedNotice(null);
    setValidationError(null);
  };

  const handleSave = () => {
    const trimmed = note.trim();
    if (!trimmed) {
      setValidationError("改判或人工确认必须填写医学依据批注，便于 GCP 审计追溯");
      setSavedNotice(null);
      return;
    }
    setValidationError(null);
    onSaveOverride(activeRow.code, selectedVerdict, trimmed);
    setSavedNotice(`已保存 ${activeRow.code} 复核结论，队列、报告与审计日志已同步`);
  };

  const handleToggleQuery = () => {
    if (queries.length === 0) {
      onCreateQuery(DEFAULT_DISCREPANCY_TEXT);
      setQueryDrawerOpen(true);
    } else {
      setQueryDrawerOpen((prev) => !prev);
    }
  };

  const pendingCount = rows.filter((r) => r.impact === "uncertain").length;
  const exclusionClearedCount =
    12 + rows.filter((r) => r.code === "EXC-05" && r.impact === "exclusion_cleared").length;
  const verdictOptions =
    activeRow.type === "inclusion" ? INCLUSION_OPTIONS : EXCLUSION_OPTIONS;

  return (
    <section
      aria-label="入排标准逐条核查表"
      className="flex h-full flex-col overflow-hidden bg-[var(--bg-surface)]"
    >
      <div className="flex min-h-10 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-[18px] py-1.5">
        <div className="tabular-num flex flex-wrap items-center gap-3.5 text-[12px]">
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-[var(--pass-border)]" />
            入选符合 <strong>4/4</strong>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-[var(--pass-border)]" />
            未触发排除 <strong>{exclusionClearedCount}</strong>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-[var(--warn-border)]" />
            待人工确认 <strong>{pendingCount}</strong>
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full bg-[#94a3b8]" />
            待PI / N/A <strong>2</strong>
          </span>
        </div>

        <div className="flex items-center gap-2 text-[12px]">
          <span className="text-[var(--ink-muted)]">排序：</span>
          <button
            type="button"
            onClick={() => setSortMode("risk")}
            className={`cursor-pointer rounded px-1.5 py-0.5 ${
              sortMode === "risk"
                ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)]"
                : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            风险置顶
          </button>
          <button
            type="button"
            onClick={() => setSortMode("protocol")}
            className={`cursor-pointer rounded px-1.5 py-0.5 ${
              sortMode === "protocol"
                ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)]"
                : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            }`}
          >
            方案编号
          </button>
        </div>
      </div>

      {/* Source Discrepancy Alert + Expandable Query Management Bar */}
      <div className="mx-[18px] mt-2.5 rounded-[var(--radius-md)] border border-[var(--alert-border)] bg-[var(--alert-bg)] px-3 py-2 text-[12px] text-[var(--alert-ink)]">
        <div className="flex items-center justify-between gap-2.5">
          <span>
            <strong>源文档矛盾：</strong>
            病程 P14 误写“2岁女童”（其余 6 份报告与 ICF 为男）；外送 G-6-PD 记“3岁”。
          </span>
          <button
            type="button"
            onClick={handleToggleQuery}
            className="shrink-0 cursor-pointer font-bold hover:underline"
          >
            {queries.length > 0
              ? `Query 清单 (${queries.length}) ${queryDrawerOpen ? "▴" : "▾"}`
              : "生成 Query"}
          </button>
        </div>

        {queryDrawerOpen && queries.length > 0 && (
          <div className="mt-2 space-y-1.5 border-t border-[var(--alert-border)] pt-2">
            {queries.map((q) => (
              <div
                key={q.id}
                className="flex items-center justify-between gap-2 rounded bg-white/80 px-2.5 py-1.5 text-[12px] text-[var(--ink-primary)]"
              >
                <div>
                  <span className="font-mono-num mr-1.5 font-bold text-[var(--alert-ink)]">
                    {q.id}
                  </span>
                  <span>{q.text}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onRemoveQuery(q.id)}
                  className="shrink-0 cursor-pointer text-[12px] font-medium text-[var(--ink-muted)] hover:text-[var(--fail-ink)]"
                >
                  撤销
                </button>
              </div>
            ))}
            <div className="text-[12px] text-[var(--ink-secondary)]">
              以上质疑已同步写入审计流水与评估报告，可点击顶栏「退回补材」一并发送给中心协调员。
            </div>
          </div>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-[18px] pt-2 pb-4">
        <table className="w-full table-fixed border-collapse">
          <thead>
            <tr className="text-left text-[12px] text-[var(--ink-muted)]">
              <th className="w-[70px] border-b border-[var(--border)] px-2 py-2 font-semibold">
                编号
              </th>
              <th className="border-b border-[var(--border)] px-2 py-2 font-semibold">
                标准条文与确定性核查明细
              </th>
              <th className="w-[116px] border-b border-[var(--border)] px-2 py-2 font-semibold">
                证据定位
              </th>
              <th className="w-[126px] border-b border-[var(--border)] px-2 py-2 text-right font-semibold">
                业务入组结论
              </th>
            </tr>
          </thead>
          <tbody>
            {orderedRows.map((row) => {
              const isSelected = row.code === activeRow.code;
              return (
                <tr
                  key={row.code}
                  onClick={() => handleRowClick(row)}
                  className={`cursor-pointer border-b border-[var(--border-subtle)] align-top transition-colors ${
                    isSelected
                      ? "bg-[var(--bg-selected)]"
                      : "hover:bg-[var(--bg-toolbar)]"
                  }`}
                >
                  <td
                    className={`font-mono-num whitespace-nowrap px-2 py-[9px] font-bold ${
                      isSelected
                        ? "text-[var(--brand)] shadow-[inset_3px_0_0_var(--brand)]"
                        : "text-[var(--ink-primary)]"
                    }`}
                  >
                    {row.code}
                  </td>
                  <td className="px-2 py-[9px]">
                    <div className="text-[13px] font-semibold text-[var(--ink-primary)]">
                      {row.title}
                    </div>
                    <div className="mt-0.5 text-[12px] text-[var(--ink-secondary)]">
                      {row.calcHighlight && (
                        <span className="font-mono-num font-semibold text-[var(--brand)]">
                          {row.calcHighlight}
                        </span>
                      )}
                      {row.calcHighlight && (row.calcDetail || row.warnDetail) && " · "}
                      {row.calcDetail}
                      {row.warnDetail && (
                        <span className="font-semibold text-[var(--warn-ink)]">
                          {row.warnDetail}
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-[9px]">
                    <span
                      className={`whitespace-nowrap text-[12px] font-medium ${
                        row.sourceLabel.includes("P")
                          ? "text-[var(--brand)]"
                          : "text-[var(--ink-muted)]"
                      }`}
                    >
                      {row.sourceLabel}
                    </span>
                  </td>
                  <td className="px-2 py-[9px] text-right">
                    <ImpactBadge impact={row.impact} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Bottom Sticky Review Action Dock */}
      <div className="flex flex-col gap-2 border-t border-[var(--border-strong)] bg-[var(--bg-toolbar)] px-[18px] py-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
          <span>
            <strong>当前复核 {activeRow.code}</strong> ·{" "}
            {validationError ? (
              <span className="font-semibold text-[var(--fail-ink)]">{validationError}</span>
            ) : savedNotice ? (
              <span className="font-semibold text-[var(--pass-ink)]">{savedNotice}</span>
            ) : (
              <span className="text-[var(--ink-secondary)]">{activeRow.aiSummary}</span>
            )}
          </span>
          <span className="text-[var(--ink-muted)]">仅作核查辅助，最终资格须由 PI 确认</span>
        </div>

        <div className="grid grid-cols-1 items-center gap-2 sm:grid-cols-[164px_1fr_118px]">
          <select
            aria-label="人工改判结论"
            value={selectedVerdict}
            onChange={(e) => setSelectedVerdict(e.target.value as EligibilityImpact)}
            className="h-[34px] rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)]"
          >
            {verdictOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <input
            type="text"
            aria-label="复核批注"
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              if (validationError) setValidationError(null);
            }}
            placeholder="输入医学复核依据与批注..."
            className="h-[34px] rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] text-[var(--ink-primary)]"
          />

          <Button
            variant={pendingCount > 0 ? "primary" : "secondary"}
            size="md"
            onClick={handleSave}
          >
            保存复核结论
          </Button>
        </div>
      </div>
    </section>
  );
}
