"use client";

import Link from "next/link";

import { TrashIcon } from "@/components/ui/icons";
import { ProgressDot, QueryStatusDot } from "@/components/ui/progress-dot";
import type { CaseWorkflowState } from "@/components/ui/status-badge";

export interface QueueRowItem {
  backendId?: string;
  caseId: string;
  siteId?: string;
  siteLabel: string;
  runLabel: string;
  criteriaVersion: string;
  sex: string;
  ageLabel: string;
  icfDate: string;
  screeningDate: string;
  totalPages: number;
  validPages: number;
  filteredNoisePages: number;
  inclusionDone: number;
  inclusionTotal: number;
  exclusionDone: number;
  exclusionTotal: number;
  pendingReview: number;
  workflowState: CaseWorkflowState;
  updatedAt: string;
  identityAlertLevel?: "none" | "discrepancy" | "cross_patient_mismatch";
  parsingDocuments?: number;
  parseProgress?: {
    progress: number;
    page?: number;
    totalPages?: number;
  };
}

interface CaseQueueTableProps {
  visibleCases: QueueRowItem[];
  totalCount: number;
  liveMode: boolean;
  loading?: boolean;
  onRequestDelete: (item: QueueRowItem) => void;
}

const STATUS_TEXT_MAP: Record<CaseWorkflowState, { label: string; colorClass: string }> = {
  in_review: { label: "待人工复核", colorClass: "text-[var(--warn-ink)]" },
  screened_pass: { label: "初筛符合", colorClass: "text-[var(--pass-ink)]" },
  excluded_alert: { label: "疑似排除", colorClass: "text-[var(--fail-ink)]" },
  need_more_info: { label: "待补材料", colorClass: "text-[var(--ink-secondary)]" },
  finalized: { label: "已定稿", colorClass: "text-[var(--brand)]" },
};

export function CaseQueueTable({
  visibleCases,
  totalCount,
  liveMode,
  loading = false,
  onRequestDelete,
}: CaseQueueTableProps) {
  return (
    <div className="mt-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)]">
      {/* Mobile Card List (< md) */}
      <div className="divide-y divide-[var(--border-subtle)] md:hidden">
        {loading ? (
          <div className="px-4 py-10 text-center text-[13px] text-[var(--ink-muted)]">
            正在加载授权中心受试者列表…
          </div>
        ) : visibleCases.length === 0 ? (
          <div className="px-4 py-10 text-center text-[13px] text-[var(--ink-muted)]">
            当前筛选条件下暂无受试者记录
          </div>
        ) : (
          visibleCases.map((item) => {
            const st = STATUS_TEXT_MAP[item.workflowState];
            const isParsing = (item.parsingDocuments ?? 0) > 0;
            const pct = Math.max(8, Math.min(99, item.parseProgress?.progress ?? 12));
            return (
              <div key={item.backendId ?? item.caseId} className="space-y-2.5 p-3.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Link
                        href={`/cases/${item.caseId}`}
                        className="font-mono-num text-[14.5px] font-bold text-[var(--brand)] hover:underline"
                      >
                        {item.caseId}
                      </Link>
                      <span className="font-mono-num rounded bg-[var(--bg-toolbar)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--ink-secondary)]">
                        {item.criteriaVersion}
                      </span>
                      <span className={`text-[12px] font-semibold ${st.colorClass}`}>
                        {st.label}
                      </span>
                    </div>
                    <div className="mt-1 text-[11.5px] text-[var(--ink-muted)]">
                      {item.sex} · {item.ageLabel} · 筛选日{" "}
                      <span className="font-mono-num">{item.screeningDate}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => onRequestDelete(item)}
                    title={`删除受试者 ${item.caseId}`}
                    aria-label={`删除受试者 ${item.caseId}`}
                    className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-surface)] text-[var(--ink-muted)] hover:border-[var(--fail-ink)] hover:bg-[var(--fail-bg)] hover:text-[var(--fail-ink)]"
                  >
                    <TrashIcon />
                  </button>
                </div>

                {isParsing ? (
                  <div className="rounded-[var(--radius-sm)] bg-[var(--brand-soft)]/50 px-2.5 py-2">
                    <div className="flex items-center justify-between text-[11.5px] font-semibold text-[var(--brand)]">
                      <span>
                        {item.parseProgress?.totalPages
                          ? `材料解析中 ${item.parseProgress.page ?? 0}/${item.parseProgress.totalPages}p`
                          : `材料解析中 (${item.parsingDocuments} 份)`}
                      </span>
                      <span className="font-mono-num">{pct}%</span>
                    </div>
                    <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/80">
                      <div
                        className="h-full animate-pulse rounded-full bg-[var(--brand)] transition-all duration-300"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-3 gap-2 rounded-[var(--radius-sm)] bg-[var(--bg-toolbar)] px-2.5 py-2 text-[11.5px]">
                    <div>
                      <div className="text-[var(--ink-muted)]">有效页</div>
                      <div className="font-mono-num mt-0.5 font-semibold text-[var(--ink-primary)]">
                        {item.validPages}/{item.totalPages}
                      </div>
                    </div>
                    <div>
                      <div className="text-[var(--ink-muted)]">入选</div>
                      <div className="font-mono-num mt-0.5 font-semibold text-[var(--ink-primary)]">
                        {item.inclusionDone}/{item.inclusionTotal}
                      </div>
                    </div>
                    <div>
                      <div className="text-[var(--ink-muted)]">排除</div>
                      <div className="font-mono-num mt-0.5 font-semibold text-[var(--ink-primary)]">
                        {item.exclusionDone}/{item.exclusionTotal}
                      </div>
                    </div>
                  </div>
                )}

                <Link
                  href={`/cases/${item.caseId}`}
                  className="flex h-9 w-full items-center justify-center rounded-[var(--radius-md)] border border-[var(--brand)]/35 bg-[var(--brand-soft)]/60 text-[12.5px] font-semibold text-[var(--brand)] active:bg-[var(--brand)] active:text-white"
                >
                  进入审核工作台 →
                </Link>
              </div>
            );
          })
        )}
      </div>

      {/* Desktop Full Table (md+) */}
      <div className="hidden overflow-x-auto md:block">
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[12px] text-[var(--ink-muted)]">
            <th className="whitespace-nowrap px-4 py-2.5 font-semibold">受试者</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 font-semibold">标准版本</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 font-semibold">受试者状态</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 font-semibold">材料解析</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 text-center font-semibold">质疑状态</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 font-semibold">入选核查</th>
            <th className="whitespace-nowrap px-3.5 py-2.5 font-semibold">排除核查</th>
            <th className="hidden whitespace-nowrap px-3.5 py-2.5 font-semibold lg:table-cell">
              人口学 / 筛选日
            </th>
            <th className="whitespace-nowrap px-3.5 py-2.5 text-right font-semibold">定稿 / 操作</th>
          </tr>
        </thead>
        <tbody className="tabular-num divide-y divide-[var(--border-subtle)] text-[13px]">
          {loading ? (
            <tr>
              <td colSpan={9} className="px-4 py-12 text-center text-[13px] text-[var(--ink-muted)]">
                正在加载授权中心受试者列表…
              </td>
            </tr>
          ) : visibleCases.length === 0 ? (
            <tr>
              <td colSpan={9} className="px-4 py-12 text-center text-[13px] text-[var(--ink-muted)]">
                当前筛选条件下暂无受试者记录
              </td>
            </tr>
          ) : (
            visibleCases.map((item) => {
              const st = STATUS_TEXT_MAP[item.workflowState];
              const isFinal = item.workflowState === "finalized";
              return (
                <tr
                  key={item.backendId ?? item.caseId}
                  className="transition-colors hover:bg-[var(--bg-toolbar)]/75"
                >
                  {/* Subject ID clickable cobalt link (eCollect style) */}
                  <td className="whitespace-nowrap px-4 py-3">
                    <div className="flex items-center gap-1.5">
                      <Link
                        href={`/cases/${item.caseId}`}
                        className="font-mono-num text-[13.5px] font-semibold text-[var(--brand)] hover:underline"
                      >
                        {item.caseId}
                      </Link>
                      {item.filteredNoisePages > 0 && (
                        <span
                          title={`自动滤除 ${item.filteredNoisePages} 页误拍/重复页`}
                          className="rounded bg-[var(--bg-toolbar)] px-1.5 py-0.5 text-[10.5px] text-[var(--ink-muted)]"
                        >
                          滤 {item.filteredNoisePages}p
                        </span>
                      )}
                    </div>
                  </td>

                  {/* Criteria Version */}
                  <td className="font-mono-num whitespace-nowrap px-3.5 py-3 text-[12.5px] text-[var(--ink-secondary)]">
                    {item.criteriaVersion}
                  </td>

                  {/* Subject Status */}
                  <td className={`whitespace-nowrap px-3.5 py-3 text-[12.5px] font-medium ${st.colorClass}`}>
                    {st.label}
                  </td>

                  {/* Material Parsing Progress Pie / Live Bar */}
                  <td className="whitespace-nowrap px-3.5 py-3">
                    {(item.parsingDocuments ?? 0) > 0 ? (
                      <div
                        className="w-[144px]"
                        title={`正在解析 ${item.parsingDocuments} 份材料，完成后自动刷新`}
                      >
                        <div className="flex items-center justify-between text-[11px] font-medium text-[var(--brand)]">
                          <span>
                            {item.parseProgress?.totalPages
                              ? `解析中 ${item.parseProgress.page ?? 0}/${item.parseProgress.totalPages}p`
                              : `解析中 (${item.parsingDocuments} 份)`}
                          </span>
                          <span className="font-mono-num">
                            {Math.max(8, Math.min(99, item.parseProgress?.progress ?? 12))}%
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[var(--border)]">
                          <div
                            className="h-full animate-pulse rounded-full bg-[var(--brand)] transition-all duration-300"
                            style={{
                              width: `${Math.max(8, Math.min(99, item.parseProgress?.progress ?? 12))}%`,
                            }}
                          />
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2 text-[12.5px] text-[var(--ink-primary)]">
                        <ProgressDot done={item.validPages} total={item.totalPages} />
                        <span className="font-mono-num">
                          {item.validPages} / {item.totalPages}
                        </span>
                      </div>
                    )}
                  </td>

                  {/* Query / Discrepancy Badge */}
                  <td className="whitespace-nowrap px-3.5 py-3 text-center">
                    <QueryStatusDot
                      count={item.pendingReview}
                      alertLevel={item.identityAlertLevel}
                    />
                  </td>

                  {/* Inclusion Progress Pie */}
                  <td className="whitespace-nowrap px-3.5 py-3">
                    <div className="flex items-center gap-2 text-[12.5px] text-[var(--ink-primary)]">
                      <ProgressDot done={item.inclusionDone} total={item.inclusionTotal} />
                      <span className="font-mono-num">
                        {item.inclusionDone} / {item.inclusionTotal}
                      </span>
                    </div>
                  </td>

                  {/* Exclusion Progress Pie */}
                  <td className="whitespace-nowrap px-3.5 py-3">
                    <div className="flex items-center gap-2 text-[12.5px] text-[var(--ink-primary)]">
                      <ProgressDot done={item.exclusionDone} total={item.exclusionTotal} />
                      <span className="font-mono-num">
                        {item.exclusionDone} / {item.exclusionTotal}
                      </span>
                    </div>
                  </td>

                  {/* Demographics & Screening Date */}
                  <td className="hidden whitespace-nowrap px-3.5 py-3 text-[12px] text-[var(--ink-secondary)] lg:table-cell">
                    <span>
                      {item.sex} · {item.ageLabel}
                    </span>
                    <span className="font-mono-num ml-2 text-[var(--ink-muted)]">
                      {item.screeningDate}
                    </span>
                  </td>

                  {/* Lock / Actions */}
                  <td className="whitespace-nowrap px-3.5 py-3 text-right">
                    <div className="inline-flex items-center justify-end gap-2">
                      <div
                        className="inline-flex items-center gap-1.5 text-[12px] text-[var(--ink-secondary)]"
                        title={isFinal ? "已定稿锁定" : "未定稿"}
                      >
                        <ProgressDot done={isFinal ? 1 : 0} total={1} />
                        <span className="font-mono-num">{isFinal ? "1 / 1" : "0 / 1"}</span>
                      </div>
                      <Link
                        href={`/cases/${item.caseId}`}
                        className="rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:text-[var(--brand)]"
                      >
                        打开
                      </Link>
                      <button
                        type="button"
                        onClick={() => onRequestDelete(item)}
                        title={`删除受试者 ${item.caseId}`}
                        aria-label={`删除受试者 ${item.caseId}`}
                        className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-surface)] text-[var(--ink-muted)] transition-colors hover:border-[var(--fail-ink)] hover:bg-[var(--fail-bg)] hover:text-[var(--fail-ink)]"
                      >
                        <TrashIcon />
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-4 py-2 text-[11.5px] text-[var(--ink-muted)] md:text-[12px]">
        <span>
          共 {visibleCases.length} / {totalCount} 例受试者
          {liveMode ? "（已接入实时后端与腾讯云 COS）" : "（离线演示模式）"}
        </span>
        <span>仅显示受试者筛选号，严禁展示患者真实姓名</span>
      </div>
    </div>
  );
}
