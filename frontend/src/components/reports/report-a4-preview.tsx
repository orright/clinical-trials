"use client";

import Link from "next/link";

import { ImpactBadge } from "@/components/ui/status-badge";
import type { ApiReportCriterionRow, ApiReportPayload } from "@/lib/api-reports";

function conclusionTone(conclusion: string): string {
  if (conclusion === "eligible_preliminary") {
    return "bg-[var(--pass-bg)] text-[var(--pass-ink)]";
  }
  if (conclusion === "excluded_alert") {
    return "bg-[var(--fail-bg)] text-[var(--fail-ink)]";
  }
  return "bg-[var(--warn-bg)] text-[var(--warn-ink)]";
}

function CriteriaSectionTable({
  title,
  rows,
}: {
  title: string;
  rows: ApiReportCriterionRow[];
}) {
  return (
    <section className="mt-5">
      <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">{title}</h3>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full min-w-[560px] border-collapse text-left text-[12px]">
        <thead>
          <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
            <th className="w-20 whitespace-nowrap px-2.5 py-2 font-semibold">编号</th>
            <th className="px-2.5 py-2 font-semibold">标准与客观医学证据</th>
            <th className="w-36 whitespace-nowrap px-2.5 py-2 font-semibold">页码索引</th>
            <th className="w-32 whitespace-nowrap px-2.5 py-2 text-right font-semibold">
              业务入组结论
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--border-subtle)]">
          {rows.map((row) => (
            <tr key={row.criterion_code}>
              <td className="font-mono-num whitespace-nowrap px-2.5 py-2 font-bold text-[var(--brand)]">
                {row.criterion_code}
              </td>
              <td className="px-2.5 py-2">
                <div className="font-medium text-[var(--ink-primary)]">{row.criterion_text}</div>
                <div className="mt-0.5 text-[var(--ink-secondary)]">{row.reasoning}</div>
                {row.human_note && (
                  <div className="mt-1 rounded bg-[var(--brand-soft)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--brand)]">
                    人工复核（{row.human_reviewer_name || "CRA"}）：{row.human_note}
                  </div>
                )}
              </td>
              <td className="px-2.5 py-2 text-[11.5px] text-[var(--ink-secondary)]">
                {row.evidences.length > 0
                  ? row.evidences.slice(0, 3).map((ev, i) => (
                      <div key={i} className="font-mono-num">
                        {ev.file_name.slice(0, 14)} · P{ev.page}
                      </div>
                    ))
                  : "—"}
              </td>
              <td className="whitespace-nowrap px-2.5 py-2 text-right">
                <ImpactBadge impact={row.effective_impact} />
              </td>
            </tr>
          ))}
        </tbody>
        </table>
      </div>
    </section>
  );
}

export function ReportA4Preview({ report }: { report: ApiReportPayload }) {
  const totalPages = report.documents.reduce((s, d) => s + d.page_count, 0);
  const validPages = report.documents.reduce((s, d) => s + d.valid_page_count, 0);

  return (
    <article className="mx-auto max-w-[840px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 shadow-[var(--shadow-sheet)] sm:p-7">
      <header className="border-b-2 border-[var(--ink-primary)] pb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-[11.5px] font-semibold tracking-wide text-[var(--brand)]">
              CLINICAL TRIAL ENROLLMENT SCREENING REPORT
            </div>
            <h2 className="mt-1 text-[20px] font-bold text-[var(--ink-primary)]">
              临床试验受试者入组审核评估报告
            </h2>
            <p className="mt-1 text-[12px] text-[var(--ink-secondary)]">
              试验方案：{report.study_code} · {report.study_name} ｜ [{report.site_code}]{" "}
              {report.site_name}
            </p>
          </div>
          <div className="text-left sm:text-right">
            <div className="font-mono-num text-[18px] font-bold text-[var(--ink-primary)]">
              {report.screening_id}
            </div>
            <div
              className={`mt-1 inline-flex rounded-[var(--radius-sm)] px-2.5 py-0.5 text-[12px] font-semibold ${conclusionTone(report.overall_conclusion)}`}
            >
              {report.overall_conclusion_zh}
            </div>
          </div>
        </div>
      </header>

      <section className="mt-4 grid grid-cols-2 gap-3 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] p-3.5 text-[12px] sm:grid-cols-4">
        <div>
          <div className="text-[var(--ink-muted)]">受试者筛选号</div>
          <div className="font-mono-num mt-0.5 font-bold">
            {report.screening_id}（{report.workflow_status_zh}）
          </div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">人口学派生特征</div>
          <div className="mt-0.5 font-semibold">
            {report.derived_sex} · {report.derived_age_label}
          </div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">ICF 签署 / 筛选基准日</div>
          <div className="font-mono-num mt-0.5 font-semibold text-[var(--pass-ink)]">
            {report.icf_date ?? "未填写"} / {report.screening_date}
          </div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">审核轮次快照</div>
          <div className="font-mono-num mt-0.5 font-semibold">
            Run v{report.run_number} ({report.criteria_version_label}) · {validPages}/{totalPages}p
          </div>
        </div>
      </section>

      <section className="mt-3 flex flex-wrap gap-3 text-[12px] text-[var(--ink-secondary)]">
        <span>
          入选符合：
          <strong className="font-mono-num text-[var(--pass-ink)]">
            {report.stats.inclusion_passed}/{report.stats.inclusion_total}
          </strong>
        </span>
        <span>
          未触发排除：
          <strong className="font-mono-num text-[var(--ink-primary)]">
            {report.stats.exclusion_cleared}
          </strong>
        </span>
        <span>
          触发排除：
          <strong className="font-mono-num text-[var(--fail-ink)]">
            {report.stats.exclusion_triggered}
          </strong>
        </span>
        <span>
          待 PI 问诊：
          <strong className="font-mono-num text-[var(--ink-primary)]">
            {report.stats.pending_pi_count}
          </strong>
        </span>
        <span>
          信息不足/待确认：
          <strong className="font-mono-num text-[var(--warn-ink)]">
            {report.stats.insufficient_count + report.stats.uncertain_count}
          </strong>
        </span>
        <span>
          人工改判：
          <strong className="font-mono-num text-[var(--brand)]">
            {report.stats.human_overridden_count}
          </strong>
        </span>
      </section>

      {(report.identity_discrepancies.length > 0 || report.queries.length > 0) && (
        <section className="mt-4 rounded-[var(--radius-md)] border border-[var(--alert-border)] bg-[var(--alert-bg)] px-4 py-2.5 text-[12px] text-[var(--alert-ink)]">
          <div className="font-bold">
            源文档矛盾提示与未关闭质疑（
            {report.identity_discrepancies.length + report.queries.length} 项）
          </div>
          {report.identity_discrepancies.map((d, i) => (
            <div key={`d-${i}`} className="mt-1">
              · {d.message}
            </div>
          ))}
          {report.queries.map((q) => (
            <div key={q.query_code} className="mt-1">
              · <strong>{q.query_code}</strong>：{q.text}（{q.created_by_name}）
            </div>
          ))}
        </section>
      )}

      {report.missing_items.length > 0 && (
        <section className="mt-3 rounded-[var(--radius-md)] border border-[var(--warn-border)] bg-[var(--warn-bg)] px-4 py-2.5 text-[12px] text-[var(--warn-ink)]">
          <div className="font-bold">缺项与待复核行动清单（{report.missing_items.length} 项）</div>
          {report.missing_items.map((m, idx) => (
            <div key={`${m.code}-${idx}`} className="mt-1">
              · [{m.source} · {m.code}] {m.title} — {m.reason}
            </div>
          ))}
        </section>
      )}

      <CriteriaSectionTable
        title={`一、入选标准逐条核对（符合 ${report.stats.inclusion_passed}/${report.stats.inclusion_total}）`}
        rows={report.inclusion_items}
      />
      <CriteriaSectionTable
        title={`二、排除标准逐条核对（共 ${report.exclusion_items.length} 项）`}
        rows={report.exclusion_items}
      />

      {report.documents.length > 0 && (
        <section className="mt-5">
          <h3 className="text-[14px] font-bold text-[var(--ink-primary)]">
            三、已摄取临床材料与脱敏质检统计（{report.documents.length} 份）
          </h3>
          <table className="mt-2 w-full border-collapse text-left text-[12px]">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-toolbar)] text-[var(--ink-muted)]">
                <th className="px-2.5 py-2 font-semibold">文档名称</th>
                <th className="px-2.5 py-2 font-semibold">类别</th>
                <th className="px-2.5 py-2 font-semibold">有效/总页</th>
                <th className="px-2.5 py-2 font-semibold">解析通道</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)]">
              {report.documents.map((d) => (
                <tr key={d.document_id}>
                  <td className="px-2.5 py-1.5 font-medium">{d.original_filename}</td>
                  <td className="px-2.5 py-1.5 text-[var(--ink-secondary)]">
                    {d.document_category}
                  </td>
                  <td className="font-mono-num px-2.5 py-1.5">
                    {d.valid_page_count}/{d.page_count}（滤除 {d.filtered_page_count}）
                  </td>
                  <td className="font-mono-num px-2.5 py-1.5 text-[var(--ink-secondary)]">
                    {d.parse_provider}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <footer className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-3.5 text-[11.5px] text-[var(--ink-muted)]">
        <span>{report.gcp_disclaimer}</span>
        <Link
          href={`/cases/${encodeURIComponent(report.screening_id)}`}
          className="no-print shrink-0 font-semibold text-[var(--brand)] hover:underline"
        >
          返回审核工作台 →
        </Link>
      </footer>
    </article>
  );
}
