"use client";

export interface LiveRunProgress {
  runId: string;
  runNumber: number;
  progress: number;
  stageLabel: string;
}

export function RunProgressBanner({ job }: { job: LiveRunProgress }) {
  const clamped = Math.max(5, Math.min(100, job.progress));
  return (
    <div className="border-b border-[var(--brand)]/25 bg-[var(--brand-soft)] px-5 py-2.5">
      <div className="flex items-center justify-between gap-3 text-[12px]">
        <div className="flex items-center gap-2 font-semibold text-[var(--brand)]">
          <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-[var(--brand)]" />
          <span>
            正在执行 AI 入排审核 Run v{job.runNumber} · {job.stageLabel}
          </span>
        </div>
        <span className="font-mono-num font-bold text-[var(--brand)]">{clamped}%</span>
      </div>
      <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/80">
        <div
          className="h-full rounded-full bg-[var(--brand)] transition-[width] duration-500 ease-out"
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}
