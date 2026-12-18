export type EligibilityImpact =
  | "eligible_pass"
  | "ineligible_fail"
  | "exclusion_cleared"
  | "excluded_fail"
  | "uncertain"
  | "pending_pi_confirmation"
  | "insufficient"
  | "not_applicable";

export type ReviewStatus = "pending" | "in_review" | "reviewed";

export const REVIEW_STATUS_META: Record<
  ReviewStatus,
  { label: string; badgeClass: string; textClass: string }
> = {
  pending: {
    label: "待审核",
    badgeClass: "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]",
    textClass: "text-[var(--ink-secondary)]",
  },
  in_review: {
    label: "审核中",
    badgeClass: "bg-[var(--warn-bg)] text-[var(--warn-ink)]",
    textClass: "text-[var(--warn-ink)]",
  },
  reviewed: {
    label: "已审核",
    badgeClass: "bg-[var(--pass-bg)] text-[var(--pass-ink)]",
    textClass: "text-[var(--pass-ink)]",
  },
};

export type CaseWorkflowState =
  | "in_review"
  | "screened_pass"
  | "excluded_alert"
  | "need_more_info"
  | "finalized";

const IMPACT_META: Record<
  EligibilityImpact,
  { label: string; styleClass: string }
> = {
  eligible_pass: {
    label: "符合入选",
    styleClass: "bg-[var(--pass-bg)] text-[var(--pass-ink)]",
  },
  ineligible_fail: {
    label: "不符合入选",
    styleClass: "bg-[var(--fail-bg)] text-[var(--fail-ink)]",
  },
  exclusion_cleared: {
    label: "未触发排除",
    styleClass: "bg-[var(--pass-bg)] text-[var(--pass-ink)]",
  },
  excluded_fail: {
    label: "触发排除",
    styleClass: "bg-[var(--fail-bg)] text-[var(--fail-ink)]",
  },
  uncertain: {
    label: "待人工确认",
    styleClass: "bg-[var(--warn-bg)] text-[var(--warn-ink)]",
  },
  pending_pi_confirmation: {
    label: "待PI问诊确认",
    styleClass: "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]",
  },
  insufficient: {
    label: "信息不足",
    styleClass: "bg-[var(--warn-bg)] text-[var(--warn-ink)]",
  },
  not_applicable: {
    label: "不适用",
    styleClass: "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]",
  },
};

const CASE_STATE_META: Record<
  CaseWorkflowState,
  { label: string; styleClass: string }
> = {
  in_review: {
    label: "待人工复核",
    styleClass: "bg-[var(--warn-bg)] text-[var(--warn-ink)]",
  },
  screened_pass: {
    label: "初筛符合标准",
    styleClass: "bg-[var(--pass-bg)] text-[var(--pass-ink)]",
  },
  excluded_alert: {
    label: "存在疑似排除项",
    styleClass: "bg-[var(--fail-bg)] text-[var(--fail-ink)]",
  },
  need_more_info: {
    label: "关键资料缺失",
    styleClass: "bg-[var(--neutral-bg)] text-[var(--neutral-ink)]",
  },
  finalized: {
    label: "已定稿归档",
    styleClass: "bg-[var(--brand-soft)] text-[var(--brand)]",
  },
};

export function ImpactBadge({ impact }: { impact: EligibilityImpact }) {
  const meta = IMPACT_META[impact];
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-[var(--radius-sm)] px-2 py-0.5 text-[12px] font-semibold ${meta.styleClass}`}
    >
      {meta.label}
    </span>
  );
}

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const meta = REVIEW_STATUS_META[status] ?? REVIEW_STATUS_META.pending;
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-[var(--radius-sm)] px-2 py-0.5 text-[12px] font-semibold ${meta.badgeClass}`}
    >
      {meta.label}
    </span>
  );
}

export function CaseStateBadge({
  state,
  pendingCount,
}: {
  state: CaseWorkflowState;
  pendingCount?: number;
}) {
  const meta = CASE_STATE_META[state];
  const label =
    state === "in_review" && pendingCount && pendingCount > 0
      ? `待人工确认 (${pendingCount})`
      : meta.label;
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-[var(--radius-sm)] px-2 py-0.5 text-[12px] font-semibold ${meta.styleClass}`}
    >
      {label}
    </span>
  );
}
