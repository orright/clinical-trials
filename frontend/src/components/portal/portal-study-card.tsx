"use client";

import type { ApiStudy, ApiUserProfile } from "@/lib/api-client";
import { resolveStudyPi, resolveStudyVersionLabel } from "@/lib/portal-context";

export type PortalTabMode = "review" | "reports";

interface PortalStudyCardProps {
  study: ApiStudy;
  user: ApiUserProfile;
  mode: PortalTabMode;
  onOpen: (study: ApiStudy) => void;
}

function formatDateShort(iso: string | null | undefined): string {
  if (!iso) return "暂无记录";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function PortalStudyCard({ study, user, mode, onOpen }: PortalStudyCardProps) {
  const stats = study.case_stats ?? {
    total_cases: 0,
    pending_cases: 0,
    in_review_cases: 0,
    reviewed_cases: 0,
    report_ready_cases: 0,
    latest_report_at: null,
    latest_activity_at: null,
  };

  const versionLabel = resolveStudyVersionLabel(study);
  const isPublished = Boolean(study.active_protocol_version || study.active_version_label);
  const piName = resolveStudyPi(study);
  const isSitePi =
    !study.is_study_wide_scope &&
    study.sites.length === 1 &&
    Boolean(study.sites[0]?.principal_investigator?.trim());

  const isAuditor =
    !user.is_tenant_admin &&
    (study.user_roles?.length ?? 0) > 0 &&
    (study.user_roles ?? []).every((r) => r === "auditor");

  const siteSummary =
    study.sites.length === 0
      ? "待配置中心"
      : study.sites.length === 1
        ? `${study.sites[0].code} · ${study.sites[0].name}`
        : `共 ${study.sites.length} 个参研中心`;

  const scopeBadge = isAuditor
    ? { label: "只读审计 · 零原件视图", tone: "warn" as const }
    : !study.is_study_wide_scope && study.sites.length > 0
      ? {
          label: `授权中心：${study.sites.map((s) => s.code).join("、")}${
            study.has_unredacted_pii_access ? " · 原件授权" : ""
          }`,
          tone: "neutral" as const,
        }
      : { label: `全项目 · ${study.sites.length} 个中心`, tone: "neutral" as const };

  return (
    <article
      role="button"
      tabIndex={0}
      onClick={() => onOpen(study)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpen(study);
        }
      }}
      className="group flex cursor-pointer flex-col justify-between rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 text-left transition-all duration-[var(--dur-fast)] hover:border-[var(--brand)] hover:shadow-[var(--shadow-sheet)] focus-visible:border-[var(--brand)]"
    >
      {/* Top: Study Title + Chips */}
      <div>
        <div className="flex items-start justify-between gap-3">
          <h3
            title={study.name}
            className="line-clamp-2 text-[15px] leading-snug font-bold text-[var(--ink-primary)] transition-colors group-hover:text-[var(--brand)]"
          >
            {study.name}
          </h3>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px]">
          <span className="font-mono-num rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-toolbar)] px-2 py-0.5 font-bold text-[var(--ink-primary)]">
            {study.code}
          </span>
          <span
            className={`font-mono-num rounded-[var(--radius-sm)] px-2 py-0.5 text-[11.5px] font-semibold ${
              isPublished
                ? "bg-[var(--brand-soft)] text-[var(--brand)]"
                : "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]"
            }`}
          >
            {isPublished ? `标准 ${versionLabel}` : "未发布标准"}
          </span>
          <span
            className={`rounded-[var(--radius-sm)] px-2 py-0.5 text-[11px] font-semibold ${
              scopeBadge.tone === "warn"
                ? "bg-[var(--warn-bg)] text-[var(--warn-ink)]"
                : "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]"
            }`}
          >
            {scopeBadge.label}
          </span>
        </div>

        {/* Metadata Grid: Sponsor, Tenant, PI, Site */}
        <dl className="mt-3.5 grid grid-cols-2 gap-x-4 gap-y-2.5 border-t border-[var(--border-subtle)] pt-3">
          <div className="min-w-0">
            <dt className="text-[11px] text-[var(--ink-muted)]">申办方</dt>
            <dd
              title={study.sponsor_name || "待维护"}
              className={`mt-0.5 truncate text-[12.5px] font-semibold ${
                study.sponsor_name ? "text-[var(--ink-primary)]" : "font-normal text-[var(--ink-muted)]"
              }`}
            >
              {study.sponsor_name || "待维护"}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-[11px] text-[var(--ink-muted)]">租户</dt>
            <dd
              title={study.tenant_name || user.tenant_name}
              className="mt-0.5 truncate text-[12.5px] font-semibold text-[var(--ink-primary)]"
            >
              {study.tenant_name || user.tenant_name}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-[11px] text-[var(--ink-muted)]">
              {isSitePi ? "主要研究员（本中心 PI）" : "主要研究员（PI）"}
            </dt>
            <dd
              title={piName || "待维护"}
              className={`mt-0.5 truncate text-[12.5px] font-semibold ${
                piName ? "text-[var(--ink-primary)]" : "font-normal text-[var(--ink-muted)]"
              }`}
            >
              {piName || "待维护"}
            </dd>
          </div>
          <div className="min-w-0">
            <dt className="text-[11px] text-[var(--ink-muted)]">参研中心</dt>
            <dd
              title={siteSummary}
              className="mt-0.5 truncate text-[12.5px] font-medium text-[var(--ink-secondary)]"
            >
              {siteSummary}
            </dd>
          </div>
        </dl>
      </div>

      {/* Bottom: Mode-specific Progress Summary + Primary CTA */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
        {mode === "review" ? (
          <div className="flex flex-wrap items-center gap-3 text-[12px] text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[var(--neutral-ink)]" />
              待审核{" "}
              <strong className="font-mono-num text-[var(--ink-primary)]">
                {stats.pending_cases}
              </strong>
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[var(--warn-border)]" />
              审核中{" "}
              <strong className="font-mono-num text-[var(--ink-primary)]">
                {stats.in_review_cases}
              </strong>
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[var(--pass-border)]" />
              已审核{" "}
              <strong className="font-mono-num text-[var(--ink-primary)]">
                {stats.reviewed_cases}
              </strong>
            </span>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-3 text-[12px] text-[var(--ink-secondary)]">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-[var(--brand)]" />
              可导出报告{" "}
              <strong className="font-mono-num text-[var(--ink-primary)]">
                {stats.report_ready_cases} 份
              </strong>
            </span>
            <span className="text-[var(--ink-muted)]">
              最近审核：
              <span className="font-mono-num text-[var(--ink-secondary)]">
                {formatDateShort(stats.latest_report_at)}
              </span>
            </span>
          </div>
        )}

        <span className="inline-flex h-8 items-center rounded-[var(--radius-md)] bg-[var(--brand)] px-3 text-[12px] font-semibold text-white transition-colors group-hover:bg-[var(--brand-hover)]">
          {mode === "review"
            ? isAuditor
              ? "只读核查 →"
              : "进入审核 →"
            : "查看审核报表 →"}
        </span>
      </div>
    </article>
  );
}
