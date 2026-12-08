/**
 * eCollect-style compact circular completion indicator (0% ring, 1-99% cobalt pie, 100% solid dot)
 * and circular query status badge.
 */
export function ProgressDot({
  done,
  total,
}: {
  done: number;
  total: number;
}) {
  const ratio = total <= 0 ? 0 : Math.max(0, Math.min(1, done / total));

  if (ratio <= 0) {
    return (
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
        <circle cx="8" cy="8" r="6" fill="none" stroke="var(--border-strong)" strokeWidth="1.5" />
      </svg>
    );
  }

  if (ratio >= 1) {
    return (
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
        <circle cx="8" cy="8" r="6.5" fill="var(--brand)" />
      </svg>
    );
  }

  // Partial pie wedge starting from 12 o'clock clockwise
  const angle = ratio * Math.PI * 2;
  const r = 6;
  const cx = 8;
  const cy = 8;
  const x = cx + r * Math.sin(angle);
  const y = cy - r * Math.cos(angle);
  const largeArc = ratio > 0.5 ? 1 : 0;
  const path = `M ${cx} ${cy} L ${cx} ${cy - r} A ${r} ${r} 0 ${largeArc} 1 ${x.toFixed(2)} ${y.toFixed(2)} Z`;

  return (
    <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
      <circle cx="8" cy="8" r="6" fill="var(--brand-soft)" stroke="var(--brand)" strokeWidth="1.2" />
      <path d={path} fill="var(--brand)" />
    </svg>
  );
}

export function QueryStatusDot({
  count,
  alertLevel = "none",
}: {
  count: number;
  alertLevel?: "none" | "discrepancy" | "cross_patient_mismatch";
}) {
  const bg =
    alertLevel === "cross_patient_mismatch"
      ? "bg-[var(--fail-ink)] text-white"
      : alertLevel === "discrepancy" || count > 0
        ? "bg-[var(--brand)] text-white"
        : "bg-[#10B981] text-white";

  const label =
    alertLevel === "cross_patient_mismatch"
      ? "!"
      : count > 0
        ? String(count)
        : "?";

  return (
    <span
      title={
        alertLevel === "cross_patient_mismatch"
          ? "存在跨患者混传告警"
          : alertLevel === "discrepancy"
            ? "存在源文档口径矛盾提示"
            : count > 0
              ? `${count} 条待核/质疑项`
              : "无未关闭质疑"
      }
      className={`font-mono-num inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${bg}`}
    >
      {label}
    </span>
  );
}
