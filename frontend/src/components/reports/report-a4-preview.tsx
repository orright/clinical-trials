"use client";

import Link from "next/link";

import type { ApiReportCriterionRow, ApiReportPayload } from "@/lib/api-reports";

function verdictToneClass(tone: string): string {
  if (tone === "pass") return "bg-[var(--pass-bg)] text-[var(--pass-ink)]";
  if (tone === "fail") return "bg-[var(--fail-bg)] text-[var(--fail-ink)]";
  if (tone === "warn") return "bg-[var(--warn-bg)] text-[var(--warn-ink)]";
  return "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]";
}

function conclusionCardStyle(code: string): { box: string; title: string } {
  if (code === "recommend_enroll") {
    return {
      box: "border-[var(--pass-ink)]/30 bg-[var(--pass-bg)]/65",
      title: "text-[var(--pass-ink)]",
    };
  }
  if (code === "not_recommend_enroll") {
    return {
      box: "border-[var(--fail-ink)]/35 bg-[var(--fail-bg)]/70",
      title: "text-[var(--fail-ink)]",
    };
  }
  return {
    box: "border-[var(--warn-ink)]/35 bg-[var(--warn-bg)]/70",
    title: "text-[var(--warn-ink)]",
  };
}

function CriteriaReviewSection({
  heading,
  tagPrefix,
  rows,
}: {
  heading: string;
  tagPrefix: string;
  rows: ApiReportCriterionRow[];
}) {
  return (
    <section className="mt-5">
      <h3 className="border-l-[3px] border-[var(--brand)] pl-2.5 text-[14.5px] font-bold text-[var(--ink-primary)]">
        {heading}
      </h3>
      <div className="mt-2.5 space-y-2.5">
        {rows.length === 0 ? (
          <div className="rounded-[var(--radius-md)] border border-[var(--border)] p-3 text-[12.5px] text-[var(--ink-muted)]">
            暂无配置条文
          </div>
        ) : (
          rows.map((row, idx) => (
            <div
              key={row.criterion_code}
              className="rounded-[var(--radius-md)] border border-[var(--border)] p-3 text-[12.5px]"
            >
              <div className="font-semibold text-[var(--ink-primary)]">
                <span className="font-mono-num text-[var(--brand)]">
                  [{tagPrefix} {idx + 1}]
                </span>
                ：{row.criterion_text}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <span className="font-semibold text-[var(--ink-secondary)]">判定结果：</span>
                <span
                  className={`inline-flex items-center gap-1 rounded-[var(--radius-sm)] px-2 py-0.5 text-[12px] font-semibold ${verdictToneClass(row.verdict_tone)}`}
                >
                  <span>{row.verdict_icon}</span>
                  <span>{row.verdict_label}</span>
                </span>
              </div>
              <div className="mt-1.5 text-[var(--ink-secondary)]">
                <span className="font-semibold text-[var(--ink-primary)]">医学证据与评分：</span>
                <span>{row.reasoning || "暂无详细医学证据描述。"}</span>
              </div>
              {row.human_note && (
                <div className="mt-1.5 rounded bg-[var(--brand-soft)] px-2.5 py-1 text-[11.5px] font-medium text-[var(--brand)]">
                  人工复核（{row.human_reviewer_name || "CRA"}）：{row.human_note}
                </div>
              )}
              {row.evidences.length > 0 && (
                <div className="font-mono-num mt-1 text-[11px] text-[var(--ink-muted)]">
                  溯源页码：
                  {row.evidences
                    .slice(0, 3)
                    .map((ev) => `${ev.file_name} P${ev.page}`)
                    .join("；")}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </section>
  );
}

export function ReportA4Preview({ report }: { report: ApiReportPayload }) {
  const concStyle = conclusionCardStyle(report.final_conclusion.recommendation_code);
  const riskList =
    report.key_risk_alerts.length > 0 ? report.key_risk_alerts : ["暂无显著异常风险提示。"];
  const missingList =
    report.missing_materials.length > 0 ? report.missing_materials : ["暂无明显缺失材料。"];

  return (
    <article className="mx-auto max-w-[840px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 shadow-[var(--shadow-sheet)] sm:p-7">
      <header className="border-b-2 border-[var(--ink-primary)] pb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-[11.5px] font-semibold tracking-wide text-[var(--brand)]">
              SCREENING PERIOD ELIGIBILITY ASSESSMENT
            </div>
            <h2 className="mt-1 text-[20px] font-bold text-[var(--ink-primary)]">
              {report.report_title || "筛选期入选评估"}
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
              className={`mt-1 inline-flex rounded-[var(--radius-sm)] px-2.5 py-0.5 text-[12px] font-semibold ${verdictToneClass(
                report.final_conclusion.recommendation_code === "recommend_enroll"
                  ? "pass"
                  : report.final_conclusion.recommendation_code === "not_recommend_enroll"
                    ? "fail"
                    : "warn",
              )}`}
            >
              {report.final_conclusion.recommendation_label}
            </div>
          </div>
        </div>
      </header>

      <section className="mt-4 grid grid-cols-2 gap-3 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] p-3.5 text-[12px] sm:grid-cols-4">
        <div>
          <div className="text-[var(--ink-muted)]">受试者筛选号</div>
          <div className="font-mono-num mt-0.5 font-bold">{report.screening_id}</div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">方案版本号</div>
          <div className="font-mono-num mt-0.5 font-semibold">
            {report.protocol_version || "—"}
          </div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">审核状态</div>
          <div className="mt-0.5 font-semibold">{report.review_status_zh}</div>
        </div>
        <div>
          <div className="text-[var(--ink-muted)]">审核日期 / 轮次</div>
          <div className="font-mono-num mt-0.5 font-semibold">
            {report.review_date || report.screening_date} · Run v{report.run_number}
          </div>
        </div>
      </section>

      {/* Section 1 */}
      <section className="mt-5">
        <h3 className="border-l-[3px] border-[var(--brand)] pl-2.5 text-[14.5px] font-bold text-[var(--ink-primary)]">
          一、患者基本医学画像
        </h3>
        <div className="mt-2.5 space-y-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)]/50 p-3.5 text-[12.5px]">
          <div>
            <strong className="text-[var(--ink-primary)]">● 人口学特征：</strong>
            <span className="text-[var(--ink-secondary)]">
              {report.patient_profile.demographics}
            </span>
          </div>
          <div>
            <strong className="text-[var(--ink-primary)]">● 核心诊断及现状：</strong>
            <span className="text-[var(--ink-secondary)]">
              {report.patient_profile.core_diagnosis_and_status}
            </span>
          </div>
        </div>
      </section>

      {/* Section 2 */}
      <CriteriaReviewSection
        heading="二、纳入标准审核（Inclusion Criteria）"
        tagPrefix="纳入标准"
        rows={report.inclusion_items}
      />

      {/* Section 3 */}
      <CriteriaReviewSection
        heading="三、排除标准审核（Exclusion Criteria）"
        tagPrefix="排除标准"
        rows={report.exclusion_items}
      />

      {/* Section 4 */}
      <section className="mt-5">
        <h3 className="border-l-[3px] border-[var(--brand)] pl-2.5 text-[14.5px] font-bold text-[var(--ink-primary)]">
          四、综合医学分析与最终结论
        </h3>
        <div className="mt-2.5 space-y-3 text-[12.5px]">
          <div className="rounded-[var(--radius-md)] border border-[var(--border)] p-3.5">
            <div className="font-bold text-[var(--ink-primary)]">● 关键异常风险提示</div>
            <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-[var(--ink-secondary)]">
              {riskList.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ol>
          </div>

          <div className="rounded-[var(--radius-md)] border border-[var(--border)] p-3.5">
            <div className="font-bold text-[var(--ink-primary)]">● 缺失材料清单</div>
            <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-[var(--ink-secondary)]">
              {missingList.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ol>
          </div>

          <div className={`rounded-[var(--radius-md)] border p-3.5 ${concStyle.box}`}>
            <div className={`text-[13.5px] font-bold ${concStyle.title}`}>
              ● 最终入组结论：{report.final_conclusion.recommendation_label}
            </div>
            <div className="mt-1 text-[var(--ink-primary)]">
              <strong>理由：</strong>
              {report.final_conclusion.reason}
            </div>
          </div>
        </div>
      </section>

      <footer className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)] pt-3.5 text-[11.5px] text-[var(--ink-muted)]">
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
