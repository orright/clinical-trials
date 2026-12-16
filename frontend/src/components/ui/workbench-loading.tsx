import { AppShellSkeleton } from "@/components/ui/page-loading";
import { LoadingRegion, Skeleton, SkeletonText } from "@/components/ui/skeleton";

/* ==========================================================================
   /cases — Subject Screening Queue Skeletons
   ========================================================================== */

export function CaseQueueMobileSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <LoadingRegion
      label="正在加载授权中心受试者列表…"
      className="divide-y divide-[var(--border-subtle)]"
    >
      {Array.from({ length: rows }).map((_, idx) => (
        <div key={idx} aria-hidden="true" className="space-y-2.5 p-3.5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex items-center gap-1.5">
                <Skeleton tone="brand" className="h-4 w-24" />
                <Skeleton tone="subtle" className="h-4 w-12" />
                <Skeleton className="h-4 w-16" />
              </div>
              <Skeleton tone="subtle" className="h-3 w-44" />
            </div>
            <Skeleton className="h-8 w-8 shrink-0" />
          </div>
          <div className="grid grid-cols-3 gap-2 rounded-[var(--radius-sm)] bg-[var(--bg-toolbar)] px-2.5 py-2">
            {Array.from({ length: 3 }).map((__, colIdx) => (
              <div key={colIdx} className="space-y-1.5">
                <Skeleton tone="subtle" className="h-3 w-10" />
                <Skeleton className="h-3.5 w-12" />
              </div>
            ))}
          </div>
          <Skeleton radius="md" tone="brand" className="h-9 w-full" />
        </div>
      ))}
    </LoadingRegion>
  );
}

/**
 * Valid HTML5 <tr> rows matching all 8 columns of CaseQueueTable (md+).
 */
export function CaseQueueTableSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <>
      <tr className="sr-only">
        <td colSpan={8} role="status" aria-live="polite">
          正在加载授权中心受试者列表…
        </td>
      </tr>
      {Array.from({ length: rows }).map((_, idx) => (
        <tr key={idx} aria-hidden="true">
          <td className="whitespace-nowrap px-4 py-3">
            <Skeleton tone="brand" className="h-4 w-24" />
          </td>
          <td className="whitespace-nowrap px-3.5 py-3">
            <Skeleton tone="subtle" className="h-4 w-12" />
          </td>
          <td className="whitespace-nowrap px-3.5 py-3">
            <Skeleton className="h-4 w-16" />
          </td>
          <td className="whitespace-nowrap px-3.5 py-3">
            <div className="flex items-center gap-2">
              <Skeleton radius="full" className="h-3.5 w-3.5 shrink-0" />
              <Skeleton tone="subtle" className="h-4 w-12" />
            </div>
          </td>
          <td className="whitespace-nowrap px-3.5 py-3">
            <div className="flex items-center gap-2">
              <Skeleton radius="full" className="h-3.5 w-3.5 shrink-0" />
              <Skeleton tone="subtle" className="h-4 w-10" />
            </div>
          </td>
          <td className="whitespace-nowrap px-3.5 py-3">
            <div className="flex items-center gap-2">
              <Skeleton radius="full" className="h-3.5 w-3.5 shrink-0" />
              <Skeleton tone="subtle" className="h-4 w-12" />
            </div>
          </td>
          <td className="hidden whitespace-nowrap px-3.5 py-3 lg:table-cell">
            <Skeleton tone="subtle" className="h-4 w-36" />
          </td>
          <td className="whitespace-nowrap px-3.5 py-3 text-right">
            <div className="inline-flex items-center justify-end gap-2">
              <Skeleton tone="subtle" className="h-4 w-11" />
              <Skeleton className="h-7 w-12" />
              <Skeleton tone="subtle" className="h-7 w-7" />
            </div>
          </td>
        </tr>
      ))}
    </>
  );
}

export function CasesPageSkeleton({ label = "正在加载受试者队列…" }: { label?: string }) {
  return (
    <AppShellSkeleton label={label} fullHeight>
      <div className="flex h-full flex-col overflow-hidden">
        <div
          aria-hidden="true"
          className="flex items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2.5 md:px-5"
        >
          <div className="flex items-center gap-4">
            <Skeleton className="h-4 w-28" />
            <Skeleton tone="subtle" className="hidden h-4 w-36 md:block" />
            <Skeleton tone="subtle" className="hidden h-4 w-24 lg:block" />
          </div>
          <Skeleton tone="subtle" className="hidden h-3.5 w-32 md:block" />
        </div>

        <div className="flex min-h-0 flex-1 flex-col overflow-hidden px-3 py-3 md:px-5 md:py-4">
          <div aria-hidden="true" className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex items-center gap-2">
              <Skeleton className="h-5 w-16" />
              <Skeleton tone="subtle" className="h-5 w-14" />
            </div>
            <div className="flex items-center gap-2.5">
              <Skeleton tone="subtle" className="h-4 w-28" />
              <Skeleton radius="md" className="h-8 w-44" />
            </div>
          </div>

          <div className="mt-3 overflow-hidden rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)]">
            <div className="md:hidden">
              <CaseQueueMobileSkeleton rows={4} />
            </div>
            <div className="hidden md:block">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr
                    aria-hidden="true"
                    className="border-b border-[var(--border)] bg-[var(--bg-toolbar)]"
                  >
                    {["w-14", "w-14", "w-16", "w-16", "w-14", "w-14", "w-24", "w-16"].map(
                      (w, idx) => (
                        <th
                          key={idx}
                          className={`px-3.5 py-2.5 ${idx === 0 ? "px-4" : ""} ${
                            idx === 6 ? "hidden lg:table-cell" : ""
                          }`}
                        >
                          <Skeleton
                            tone="subtle"
                            className={`h-3.5 ${w} ${idx === 7 ? "ml-auto" : ""}`}
                          />
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  <CaseQueueTableSkeleton rows={6} />
                </tbody>
              </table>
            </div>
            <div
              aria-hidden="true"
              className="flex items-center justify-between border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-4 py-2"
            >
              <Skeleton tone="subtle" className="h-3.5 w-44" />
              <Skeleton tone="subtle" className="hidden h-3.5 w-48 sm:block" />
            </div>
          </div>
        </div>
      </div>
    </AppShellSkeleton>
  );
}

/* ==========================================================================
   /cases/[caseId] — Dual-Column Clinical Review Workbench Skeletons
   ========================================================================== */

export function CaseWorkbenchTopBarSkeleton({ caseId }: { caseId?: string }) {
  return (
    <>
      <div className="flex min-w-0 items-center gap-2">
        <Skeleton radius="md" className="h-[30px] w-20" />
        <span aria-hidden="true" className="hidden text-[var(--border-strong)] sm:inline">
          /
        </span>
        {caseId ? (
          <span className="font-mono-num truncate text-[14px] font-bold text-[var(--ink-primary)]">
            {caseId}
          </span>
        ) : (
          <Skeleton className="h-4 w-24" />
        )}
      </div>
      <div aria-hidden="true" className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        <Skeleton radius="md" tone="subtle" className="h-8 w-20 sm:w-28" />
        <Skeleton radius="md" tone="subtle" className="hidden h-8 w-24 md:block" />
        <Skeleton radius="md" tone="brand" className="h-8 w-24 sm:w-32" />
      </div>
    </>
  );
}

export function CaseWorkbenchBodySkeleton({
  label = "正在读取受试者案例与审核轮次…",
}: {
  label?: string;
}) {
  return (
    <LoadingRegion label={label} className="flex h-full flex-col overflow-hidden">
      {/* Study / Site / Subject Metadata Strip */}
      <div
        aria-hidden="true"
        className="flex flex-wrap items-center gap-4 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2 md:px-5"
      >
        <Skeleton className="h-3.5 w-36" />
        <Skeleton tone="subtle" className="h-3.5 w-28" />
        <Skeleton tone="brand" className="h-3.5 w-32" />
      </div>

      {/* Workbench Action Toolbar */}
      <div
        aria-hidden="true"
        className="flex items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-toolbar)] px-3 py-2 md:px-5 md:py-2.5"
      >
        <div className="flex items-center gap-2.5">
          <Skeleton className="h-7 w-7" />
          <Skeleton className="h-5 w-24" />
          <Skeleton tone="subtle" className="h-5 w-16" />
          <Skeleton radius="sm" tone="subtle" className="h-7 w-28" />
        </div>
      </div>

      {/* Mobile Quick Tabs (< lg) */}
      <div
        aria-hidden="true"
        className="flex shrink-0 items-center gap-1.5 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-1.5 lg:hidden"
      >
        <Skeleton tone="brand" className="h-6 w-20" />
        <Skeleton tone="subtle" className="h-6 w-24" />
        <Skeleton tone="subtle" className="h-6 w-20" />
      </div>

      {/* Main Split: 264px Left Tree + Dual-Pane Clinical Workspace */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left Tree Sidebar (264px on lg+) */}
        <aside
          aria-hidden="true"
          className="hidden w-[264px] shrink-0 flex-col gap-3 border-r border-[var(--border)] bg-[var(--bg-toolbar)] px-3 py-3 lg:flex"
        >
          <Skeleton tone="brand" radius="md" className="h-8 w-full" />

          <div className="space-y-1.5 pt-1">
            <Skeleton tone="subtle" className="h-3.5 w-28" />
            {Array.from({ length: 3 }).map((_, idx) => (
              <div key={idx} className="flex items-center justify-between px-2 py-1.5">
                <div className="flex items-center gap-2">
                  <Skeleton radius="full" className="h-3.5 w-3.5" />
                  <Skeleton className="h-3.5 w-24" />
                </div>
                <Skeleton tone="subtle" className="h-3.5 w-9" />
              </div>
            ))}
          </div>

          <div className="space-y-1.5 border-t border-[var(--border)] pt-3">
            <div className="flex items-center justify-between">
              <Skeleton tone="subtle" className="h-3.5 w-24" />
              <Skeleton tone="brand" className="h-5 w-12" />
            </div>
            {Array.from({ length: 3 }).map((_, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between rounded-[var(--radius-sm)] bg-[var(--bg-surface)]/70 px-2.5 py-2"
              >
                <Skeleton className="h-3.5 w-32" />
                <Skeleton tone="subtle" className="h-3.5 w-10" />
              </div>
            ))}
          </div>
        </aside>

        {/* Right Workspace: Split Clinical Info / Criteria & Document Preview */}
        <div
          aria-hidden="true"
          className="flex min-w-0 flex-1 flex-col overflow-hidden bg-[var(--bg-surface)]"
        >
          <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden xl:grid-cols-[1.05fr_0.95fr]">
            {/* Left Clinical Metadata / Document Sheet Column */}
            <div className="overflow-hidden border-b border-[var(--border-subtle)] px-4 py-4 md:px-6 md:py-5 xl:border-r xl:border-b-0">
              <div className="space-y-2">
                <Skeleton className="h-5 w-32" />
                <Skeleton tone="subtle" className="h-3.5 w-20" />
              </div>

              <div className="mt-5 divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
                {Array.from({ length: 6 }).map((_, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-1 gap-1.5 py-3 sm:grid-cols-[160px_1fr] sm:items-center"
                  >
                    <Skeleton tone="subtle" className="h-3.5 w-28" />
                    <Skeleton
                      className="h-4"
                      style={{ width: idx % 2 === 0 ? "72%" : "58%" }}
                    />
                  </div>
                ))}
              </div>
            </div>

            {/* Right Inclusion / Exclusion Checklist Column */}
            <div className="hidden flex-col gap-2.5 overflow-hidden bg-[var(--bg-toolbar)]/45 px-5 py-5 xl:flex">
              <div className="flex items-center justify-between pb-1">
                <Skeleton className="h-4 w-28" />
                <Skeleton tone="subtle" className="h-3.5 w-14" />
              </div>
              {Array.from({ length: 5 }).map((_, idx) => (
                <div
                  key={idx}
                  className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] p-3.5"
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2">
                      <Skeleton tone="brand" className="h-4 w-12" />
                      <Skeleton className="h-4 w-44" />
                    </div>
                    <Skeleton tone="subtle" className="h-5 w-20" />
                  </div>
                  <SkeletonText
                    widths={["92%", "68%"]}
                    lineHeightClass="h-3"
                    gapClass="space-y-1.5"
                    className="mt-2.5"
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="hidden items-center justify-between border-t border-[var(--border)] bg-[var(--bg-toolbar)] px-6 py-2 sm:flex">
            <Skeleton tone="subtle" className="h-3 w-56" />
            <Skeleton tone="subtle" className="h-3 w-64" />
          </div>
        </div>
      </div>
    </LoadingRegion>
  );
}

export function CaseWorkbenchSkeleton({
  caseId,
  label,
}: {
  caseId?: string;
  label?: string;
}) {
  const effectiveLabel =
    label ??
    (caseId ? `正在读取受试者 ${caseId} 的解析文档与审核轮次…` : "正在加载案例复核工作台…");

  return (
    <AppShellSkeleton
      label={effectiveLabel}
      fullHeight
      showStudySwitcher={false}
      topBarSlot={<CaseWorkbenchTopBarSkeleton caseId={caseId} />}
    >
      <CaseWorkbenchBodySkeleton label={effectiveLabel} />
    </AppShellSkeleton>
  );
}

/**
 * A4-proportioned clinical scan sheet skeleton with a subtle vertical scan beam.
 */
export function ScanDocumentPageSkeleton({ pageNum }: { pageNum: number }) {
  return (
    <LoadingRegion
      label={`正在安全渲染第 P${pageNum} 页原始扫描稿…`}
      className="flex justify-center py-2"
    >
      <div
        aria-hidden="true"
        className="relative aspect-[210/297] w-full max-w-[440px] overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] p-6 shadow-[var(--shadow-sheet)]"
      >
        <div className="cra-scan-beam pointer-events-none absolute inset-x-0 top-0 z-10 h-20 border-b border-[var(--brand)]/25" />

        <div className="flex items-start justify-between border-b border-[var(--border)] pb-4">
          <div className="space-y-2">
            <Skeleton className="h-4 w-36" />
            <Skeleton tone="subtle" className="h-3 w-24" />
          </div>
          <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
            P{pageNum}
          </span>
        </div>

        <div className="mt-5 grid grid-cols-3 gap-3 border-b border-[var(--border-subtle)] pb-4">
          <Skeleton tone="subtle" className="h-3.5 w-full" />
          <Skeleton tone="subtle" className="h-3.5 w-4/5" />
          <Skeleton tone="subtle" className="h-3.5 w-3/4" />
        </div>

        <div className="mt-5 space-y-3">
          {Array.from({ length: 7 }).map((_, idx) => (
            <div key={idx} className="grid grid-cols-[1.2fr_0.6fr_0.5fr] gap-3">
              <Skeleton tone={idx === 0 ? "default" : "subtle"} className="h-3.5 w-4/5" />
              <Skeleton tone="subtle" className="h-3.5 w-3/4" />
              <Skeleton tone="subtle" className="h-3.5 w-2/3" />
            </div>
          ))}
        </div>

        <div className="mt-7 space-y-2 border-t border-[var(--border-subtle)] pt-4">
          <Skeleton className="h-3.5 w-28" />
          <SkeletonText widths={["100%", "92%", "74%"]} lineHeightClass="h-3" />
        </div>
      </div>
    </LoadingRegion>
  );
}
