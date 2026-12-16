import { AppShellSkeleton } from "@/components/ui/page-loading";
import { LoadingRegion, Skeleton, SkeletonText } from "@/components/ui/skeleton";

/* ==========================================================================
   /reports — Clinical Report Center Skeletons
   ========================================================================== */

export function ReportA4Skeleton({ label = "正在加载评估报告快照…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="mx-auto max-w-[840px] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 shadow-[var(--shadow-sheet)] sm:p-7"
    >
      <div aria-hidden="true">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b-2 border-[var(--border-strong)] pb-4">
          <div className="space-y-2">
            <Skeleton tone="brand" className="h-3.5 w-56" />
            <Skeleton className="h-6 w-64" />
            <Skeleton tone="subtle" className="h-3.5 w-80 max-w-full" />
          </div>
          <div className="space-y-2 sm:flex sm:flex-col sm:items-end">
            <Skeleton className="h-6 w-28" />
            <Skeleton tone="brand" className="h-5 w-24" />
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 rounded-[var(--radius-md)] bg-[var(--bg-toolbar)] p-3.5 sm:grid-cols-4">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="space-y-1.5">
              <Skeleton tone="subtle" className="h-3 w-16" />
              <Skeleton className="h-4 w-20" />
            </div>
          ))}
        </div>

        <div className="mt-6 space-y-3">
          <Skeleton className="h-4 w-36" />
          <div className="overflow-hidden rounded-[var(--radius-sm)] border border-[var(--border)]">
            <div className="grid grid-cols-[72px_1fr_110px_96px] gap-3 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-3 py-2.5">
              <Skeleton tone="subtle" className="h-3.5 w-10" />
              <Skeleton tone="subtle" className="h-3.5 w-32" />
              <Skeleton tone="subtle" className="h-3.5 w-16" />
              <Skeleton tone="subtle" className="ml-auto h-3.5 w-16" />
            </div>
            <div className="divide-y divide-[var(--border-subtle)]">
              {Array.from({ length: 5 }).map((_, idx) => (
                <div
                  key={idx}
                  className="grid grid-cols-[72px_1fr_110px_96px] items-start gap-3 px-3 py-3"
                >
                  <Skeleton tone="brand" className="h-4 w-11" />
                  <SkeletonText widths={["88%", "66%"]} lineHeightClass="h-3" gapClass="space-y-1.5" />
                  <Skeleton tone="subtle" className="h-3.5 w-20" />
                  <Skeleton tone="subtle" className="ml-auto h-5 w-20" />
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </LoadingRegion>
  );
}

export function ReportsBodySkeleton({ label = "正在加载授权评估报告列表…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="grid h-full grid-cols-1 overflow-hidden lg:grid-cols-[276px_1fr]"
    >
      <aside
        aria-hidden="true"
        className="flex max-h-[200px] flex-col gap-2 overflow-hidden border-b border-[var(--border)] bg-[var(--bg-surface)] p-3 lg:max-h-none lg:border-r lg:border-b-0 lg:p-3.5"
      >
        <Skeleton tone="subtle" className="mx-2 mb-1 h-3.5 w-36" />
        {Array.from({ length: 5 }).map((_, idx) => (
          <div
            key={idx}
            className={`rounded-[var(--radius-md)] px-3 py-2.5 ${
              idx === 0 ? "bg-[var(--bg-selected)]/70" : "bg-[var(--bg-toolbar)]/50"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <Skeleton tone={idx === 0 ? "brand" : "default"} className="h-4 w-24" />
              <Skeleton tone="subtle" className="h-4 w-14" />
            </div>
            <div className="mt-2 flex items-center justify-between">
              <Skeleton tone="subtle" className="h-3 w-20" />
              <Skeleton tone="subtle" className="h-3 w-12" />
            </div>
          </div>
        ))}
      </aside>

      <section className="overflow-hidden bg-[var(--bg-reader)] p-3.5 md:p-6">
        <ReportA4Skeleton label={label} />
      </section>
    </LoadingRegion>
  );
}

export function ReportsPageSkeleton({ label = "正在加载报告中心…" }: { label?: string }) {
  return (
    <AppShellSkeleton
      label={label}
      fullHeight
      topBarSlot={
        <>
          <Skeleton tone="brand" className="h-7 w-32" />
          <div aria-hidden="true" className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Skeleton radius="md" tone="subtle" className="h-8 w-16 md:w-28" />
            <Skeleton radius="md" tone="subtle" className="h-8 w-16 md:w-24" />
            <Skeleton radius="md" tone="brand" className="h-8 w-20 sm:w-32" />
          </div>
        </>
      }
    >
      <ReportsBodySkeleton label={label} />
    </AppShellSkeleton>
  );
}

/* ==========================================================================
   /studies — Study & Criteria Configuration Skeletons
   ========================================================================== */

export function StudiesBodySkeleton({ label = "正在加载试验项目列表…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="grid h-full grid-cols-1 overflow-hidden lg:grid-cols-[288px_1fr]"
    >
      <aside
        aria-hidden="true"
        className="flex max-h-[210px] flex-col gap-2 overflow-hidden border-b border-[var(--border)] bg-[var(--bg-surface)] p-3 lg:max-h-none lg:border-r lg:border-b-0 lg:p-3.5"
      >
        <Skeleton tone="subtle" className="mx-2 mb-1 h-3.5 w-32" />
        {Array.from({ length: 4 }).map((_, idx) => (
          <div
            key={idx}
            className={`rounded-[var(--radius-md)] px-3 py-2.5 ${
              idx === 0 ? "bg-[var(--bg-selected)]/70" : "bg-[var(--bg-toolbar)]/50"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <Skeleton tone={idx === 0 ? "brand" : "default"} className="h-4 w-24" />
              <Skeleton tone="subtle" className="h-4 w-12" />
            </div>
            <Skeleton tone="subtle" className="mt-2 h-3.5 w-11/12" />
            <div className="mt-2 flex items-center justify-between">
              <Skeleton tone="subtle" className="h-3 w-16" />
              <Skeleton tone="subtle" className="h-3 w-20" />
            </div>
          </div>
        ))}
      </aside>

      <section aria-hidden="true" className="overflow-hidden bg-[var(--bg-canvas)] p-3.5 md:p-6">
        <div className="mx-auto max-w-[1040px] space-y-5">
          <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
            <div className="flex flex-wrap items-center gap-2">
              <Skeleton tone="brand" className="h-5 w-24" />
              <Skeleton tone="subtle" className="h-5 w-28" />
              <Skeleton tone="subtle" className="h-4 w-32" />
            </div>
            <Skeleton className="mt-2.5 h-6 w-2/3" />
            <div className="mt-3 flex flex-wrap gap-5">
              <Skeleton tone="subtle" className="h-3.5 w-40" />
              <Skeleton tone="subtle" className="h-3.5 w-32" />
            </div>
            <div className="mt-5 flex items-center gap-5 border-t border-[var(--border-subtle)] pt-3">
              <Skeleton tone="brand" className="h-5 w-24" />
              <Skeleton tone="subtle" className="h-5 w-24" />
              <Skeleton tone="subtle" className="h-5 w-24" />
            </div>
          </div>

          <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
            <div className="flex items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
              <div className="flex items-center gap-2">
                <Skeleton className="h-7 w-24" />
                <Skeleton tone="subtle" className="h-7 w-24" />
              </div>
              <Skeleton tone="brand" radius="md" className="h-8 w-32" />
            </div>
            <div className="mt-4 space-y-3">
              {Array.from({ length: 5 }).map((_, idx) => (
                <div
                  key={idx}
                  className="flex items-start justify-between gap-4 rounded-[var(--radius-md)] border border-[var(--border-subtle)] px-3.5 py-3"
                >
                  <div className="flex min-w-0 flex-1 items-start gap-3">
                    <Skeleton tone="brand" className="h-4 w-12 shrink-0" />
                    <SkeletonText
                      widths={["82%", "56%"]}
                      lineHeightClass="h-3.5"
                      gapClass="space-y-1.5"
                      className="flex-1"
                    />
                  </div>
                  <Skeleton tone="subtle" className="h-5 w-16 shrink-0" />
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>
    </LoadingRegion>
  );
}

export function StudiesPageSkeleton({ label = "正在加载试验项目管理…" }: { label?: string }) {
  return (
    <AppShellSkeleton
      label={label}
      fullHeight
      topBarSlot={
        <>
          <Skeleton tone="subtle" className="hidden h-4 w-28 xl:block" />
          <Skeleton tone="brand" radius="md" className="ml-auto h-8 w-28 sm:w-32" />
        </>
      }
    >
      <StudiesBodySkeleton label={label} />
    </AppShellSkeleton>
  );
}

/* ==========================================================================
   /tenant — Tenant & User Administration Skeletons
   ========================================================================== */

export function TenantBodySkeleton({ label = "正在加载租户数据…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="h-full overflow-hidden bg-[var(--bg-canvas)] p-3.5 md:p-6"
    >
      <div aria-hidden="true" className="mx-auto max-w-[1120px] space-y-5">
        <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 shadow-[var(--shadow-sheet)]">
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
            <div className="space-y-2">
              <Skeleton tone="subtle" className="h-3.5 w-40" />
              <div className="flex items-center gap-2.5">
                <Skeleton className="h-6 w-48" />
                <Skeleton tone="subtle" className="h-5 w-20" />
              </div>
            </div>
            <Skeleton tone="subtle" className="h-3.5 w-32" />
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {Array.from({ length: 4 }).map((_, idx) => (
              <div
                key={idx}
                className="rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-toolbar)]/70 px-4 py-3"
              >
                <Skeleton tone="subtle" className="h-3 w-20" />
                <Skeleton className="mt-2 h-6 w-16" />
              </div>
            ))}
          </div>
        </section>

        <section className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] shadow-[var(--shadow-sheet)]">
          <div className="flex items-center justify-between border-b border-[var(--border)] px-5 py-3.5">
            <Skeleton className="h-4 w-32" />
            <Skeleton tone="subtle" className="hidden h-3.5 w-72 sm:block" />
          </div>
          <div className="divide-y divide-[var(--border-subtle)]">
            <div className="grid grid-cols-6 gap-4 bg-[var(--bg-toolbar)] px-4 py-2.5">
              {Array.from({ length: 6 }).map((_, idx) => (
                <Skeleton
                  key={idx}
                  tone="subtle"
                  className={`h-3.5 w-16 ${idx === 5 ? "ml-auto" : ""}`}
                />
              ))}
            </div>
            {Array.from({ length: 5 }).map((_, rowIdx) => (
              <div key={rowIdx} className="grid grid-cols-6 items-center gap-4 px-4 py-3">
                <Skeleton className="h-4 w-20" />
                <Skeleton tone="subtle" className="h-3.5 w-36" />
                <Skeleton tone="brand" className="h-5 w-16" />
                <Skeleton tone="subtle" className="h-3.5 w-12" />
                <Skeleton tone="subtle" className="h-5 w-12" />
                <Skeleton tone="subtle" className="ml-auto h-3.5 w-24" />
              </div>
            ))}
          </div>
        </section>
      </div>
    </LoadingRegion>
  );
}

export function TenantPageSkeleton({ label = "正在加载租户与账号管理…" }: { label?: string }) {
  return (
    <AppShellSkeleton
      label={label}
      fullHeight
      showStudySwitcher={false}
      topBarSlot={
        <>
          <div className="flex items-center gap-2">
            <Skeleton radius="md" className="h-[30px] w-24" />
            <Skeleton className="h-4 w-28" />
          </div>
          <Skeleton tone="brand" radius="md" className="h-8 w-28" />
        </>
      }
    >
      <TenantBodySkeleton label={label} />
    </AppShellSkeleton>
  );
}

/* ==========================================================================
   /audit — Append-Only Compliance Audit Center Skeletons
   ========================================================================== */

export function AuditTableRowsSkeleton({ rows = 7 }: { rows?: number }) {
  return (
    <>
      <tr className="sr-only">
        <td colSpan={6} role="status" aria-live="polite">
          正在加载审计日志…
        </td>
      </tr>
      {Array.from({ length: rows }).map((_, idx) => (
        <tr key={idx} aria-hidden="true">
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton className="h-4 w-20" />
          </td>
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton tone="subtle" className="h-4 w-32" />
          </td>
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton tone="subtle" className="h-4 w-24" />
          </td>
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton tone="brand" className="h-4 w-24" />
          </td>
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton className="h-4 w-24" />
          </td>
          <td className="px-4 py-3">
            <Skeleton
              tone="subtle"
              className="h-4"
              style={{ width: idx % 2 === 0 ? "88%" : "70%" }}
            />
          </td>
        </tr>
      ))}
    </>
  );
}

export function AuditBodySkeleton({ label = "正在核验访问权限…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="flex h-full flex-col gap-4 overflow-hidden p-3.5 md:p-5"
    >
      <div
        aria-hidden="true"
        className="grid grid-cols-1 gap-3 border-b border-[var(--border)] pb-3.5 md:grid-cols-3 md:divide-x md:divide-[var(--border)]"
      >
        {Array.from({ length: 3 }).map((_, idx) => (
          <div
            key={idx}
            className={`space-y-2 ${idx === 0 ? "md:pr-5" : idx === 1 ? "md:px-5" : "md:pl-5"}`}
          >
            <Skeleton tone="subtle" className="h-3.5 w-28" />
            <Skeleton className="h-6 w-36" />
            <Skeleton tone="subtle" className="h-3.5 w-11/12" />
          </div>
        ))}
      </div>

      <div aria-hidden="true" className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <Skeleton radius="md" className="h-8 w-full sm:w-80" />
          <Skeleton radius="md" tone="subtle" className="h-8 w-full sm:w-28" />
        </div>
        <Skeleton tone="subtle" className="h-3.5 w-32" />
      </div>

      <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)]">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr
              aria-hidden="true"
              className="border-b border-[var(--border)] bg-[var(--bg-toolbar)]"
            >
              {["w-16", "w-14", "w-20", "w-16", "w-16", "w-36"].map((w, idx) => (
                <th key={idx} className="px-4 py-2.5">
                  <Skeleton tone="subtle" className={`h-3.5 ${w}`} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)]">
            <AuditTableRowsSkeleton rows={7} />
          </tbody>
        </table>
      </div>
    </LoadingRegion>
  );
}

export function AuditPageSkeleton({ label = "正在加载审计中心…" }: { label?: string }) {
  return (
    <AppShellSkeleton
      label={label}
      fullHeight
      topBarSlot={
        <>
          <Skeleton tone="subtle" className="hidden h-5 w-24 sm:block" />
          <Skeleton radius="md" tone="subtle" className="ml-auto h-8 w-28" />
        </>
      }
    >
      <AuditBodySkeleton label={label} />
    </AppShellSkeleton>
  );
}
