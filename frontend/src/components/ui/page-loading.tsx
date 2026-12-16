import type { ReactNode } from "react";

import { BrandIcon } from "@/components/ui/brand-logo";
import { LoadingRegion, Skeleton, TopProgressBar } from "@/components/ui/skeleton";

/**
 * Calm brand shimmer transition used when redirecting unauthenticated sessions
 * or during bare root route transitions.
 */
export function AuthBrandTransition({ label = "正在核验登录态…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="relative flex min-h-[100dvh] flex-col items-center justify-center bg-[var(--bg-canvas)] px-4"
    >
      <TopProgressBar fixed />
      <div className="flex flex-col items-center gap-4">
        <div className="relative flex h-16 w-16 items-center justify-center">
          <span
            aria-hidden="true"
            className="cra-brand-ring absolute inset-0 rounded-[18px] border border-[var(--brand)]/25 bg-[var(--brand-soft)]/55"
          />
          <BrandIcon size={40} className="relative z-10 rounded-[10px]" />
        </div>
        <div aria-hidden="true" className="flex items-center gap-1.5">
          <Skeleton tone="brand" radius="full" className="h-1.5 w-8" />
          <Skeleton tone="default" radius="full" className="h-1.5 w-14" />
          <Skeleton tone="subtle" radius="full" className="h-1.5 w-5" />
        </div>
      </div>
    </LoadingRegion>
  );
}

interface AppShellSkeletonProps {
  label?: string;
  fullHeight?: boolean;
  showStudySwitcher?: boolean;
  topBarSlot?: ReactNode;
  children: ReactNode;
}

/**
 * 1:1 structural replica of AppShell (52px global topbar + main canvas)
 * with a top 2px clinical cobalt progress hairline.
 */
export function AppShellSkeleton({
  label = "正在加载工作区…",
  fullHeight = true,
  showStudySwitcher = true,
  topBarSlot,
  children,
}: AppShellSkeletonProps) {
  return (
    <LoadingRegion
      label={label}
      className={`relative flex w-full flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)] ${
        fullHeight ? "h-[100dvh] overflow-hidden" : "min-h-[100dvh]"
      }`}
    >
      <TopProgressBar />
      <header className="relative z-30 flex min-h-[52px] shrink-0 items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 md:h-[52px] md:gap-2.5 md:px-4">
        <div className="flex min-w-0 shrink items-center gap-2">
          <BrandIcon size={28} />
          {showStudySwitcher && (
            <>
              <Skeleton radius="md" className="h-[30px] w-[72px] sm:w-[96px]" />
              <span aria-hidden="true" className="hidden text-[var(--border-strong)] sm:inline">
                /
              </span>
              <Skeleton
                radius="md"
                tone="subtle"
                className="h-[30px] w-[140px] sm:w-[220px] xl:w-[260px]"
              />
            </>
          )}
        </div>

        <div className="flex min-w-0 flex-1 items-center justify-between gap-2 border-l border-[var(--border-subtle)] pl-2.5 md:gap-3">
          {topBarSlot ?? (
            <>
              <Skeleton tone="brand" className="hidden h-5 w-20 sm:block" />
              <Skeleton tone="brand" radius="md" className="ml-auto h-8 w-24 sm:w-32" />
            </>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5 border-l border-[var(--border)] pl-2.5">
          <Skeleton radius="full" tone="subtle" className="hidden h-7 w-7 xl:block 2xl:w-20" />
          <Skeleton radius="md" tone="subtle" className="h-8 w-8" />
          <Skeleton radius="full" className="h-8 w-12 2xl:w-24" />
        </div>
      </header>

      <main className={fullHeight ? "min-h-0 flex-1 overflow-hidden" : "min-h-0 flex-1"}>
        {children}
      </main>
    </LoadingRegion>
  );
}

/**
 * Inline metric shimmer pills inside WorkspaceAppCard footer while study stats load.
 */
export function WorkspaceMetricsSkeleton({ count = 3 }: { count?: number }) {
  const widths = ["w-16", "w-14", "w-14"];
  return (
    <span role="status" aria-busy="true" className="inline-flex items-center gap-3">
      <span className="sr-only">正在汇总项目统计…</span>
      {Array.from({ length: count }).map((_, idx) => (
        <Skeleton
          key={idx}
          tone="subtle"
          className={`h-4 ${widths[idx % widths.length]}`}
        />
      ))}
    </span>
  );
}

/**
 * 1:1 skeleton for the Recent Studies 4-column list in /workspace.
 */
export function WorkspaceRecentStudiesSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <LoadingRegion
      label="正在加载授权项目…"
      className="divide-y divide-[var(--border-subtle)]"
    >
      {Array.from({ length: rows }).map((_, idx) => (
        <div
          key={idx}
          className="grid grid-cols-1 items-center gap-2.5 px-4 py-3.5 md:grid-cols-[180px_1fr_170px_104px]"
        >
          <div className="flex items-center gap-2">
            <Skeleton className="h-6 w-24" />
            <Skeleton tone="brand" className="h-5 w-12" />
          </div>
          <div className="min-w-0 space-y-1.5">
            <Skeleton className="h-4 w-3/4 max-w-[340px]" />
            <Skeleton tone="subtle" className="h-3 w-1/2 max-w-[240px]" />
          </div>
          <Skeleton tone="subtle" className="h-4 w-32" />
          <div className="md:flex md:justify-end">
            <Skeleton radius="md" className="h-7 w-20" />
          </div>
        </div>
      ))}
    </LoadingRegion>
  );
}

function WorkspaceAppCardSkeleton({ primary = false }: { primary?: boolean }) {
  return (
    <div
      aria-hidden="true"
      className={`flex flex-col justify-between gap-4 rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5 ${
        primary ? "border-l-[3px] border-l-[var(--brand)]" : ""
      }`}
    >
      <div>
        <div className="flex items-start gap-3">
          <Skeleton
            radius="lg"
            tone={primary ? "brand" : "subtle"}
            className="h-10 w-10 shrink-0"
          />
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex items-center gap-2">
              <Skeleton className="h-4 w-28" />
              <Skeleton tone="subtle" className="h-5 w-20" />
            </div>
            <Skeleton tone="subtle" className="h-3 w-52 max-w-full" />
          </div>
        </div>
        <div className="mt-3.5 space-y-2">
          <Skeleton tone="subtle" className="h-3.5 w-full" />
          <Skeleton tone="subtle" className="h-3.5 w-5/6" />
        </div>
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
        <div className="flex items-center gap-3">
          <Skeleton tone="subtle" className="h-4 w-16" />
          <Skeleton tone="subtle" className="h-4 w-14" />
        </div>
        <Skeleton radius="md" tone={primary ? "brand" : "default"} className="h-7 w-24" />
      </div>
    </div>
  );
}

/**
 * Full-page 1:1 skeleton for /workspace during auth check.
 */
export function WorkspacePageSkeleton({ label = "正在核验登录态…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="relative min-h-[100dvh] bg-[var(--bg-canvas)] text-[var(--ink-primary)]"
    >
      <TopProgressBar fixed />
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-surface)] px-4 sm:px-7">
        <div className="flex items-center gap-2.5">
          <BrandIcon size={32} />
          <Skeleton className="h-4 w-24" />
          <span aria-hidden="true" className="hidden h-4 w-px bg-[var(--border-strong)] sm:inline-block" />
          <Skeleton tone="subtle" className="hidden h-4 w-16 sm:block" />
        </div>
        <div className="flex items-center gap-2.5 sm:gap-3.5">
          <Skeleton radius="md" tone="subtle" className="hidden h-7 w-44 md:block" />
          <Skeleton radius="full" className="h-9 w-36" />
          <Skeleton radius="md" tone="subtle" className="h-8 w-16" />
        </div>
      </header>

      <main className="mx-auto max-w-[1120px] px-4 py-7 sm:px-6">
        <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-5">
          <div className="space-y-2">
            <Skeleton className="h-6 w-44" />
            <Skeleton tone="subtle" className="h-4 w-96 max-w-full" />
          </div>
          <div className="space-y-1.5 sm:flex sm:flex-col sm:items-end">
            <Skeleton tone="subtle" className="h-3.5 w-48" />
            <Skeleton tone="subtle" className="h-3.5 w-36" />
          </div>
        </section>

        <div className="mt-6 mb-3 flex items-center justify-between">
          <Skeleton className="h-3.5 w-24" />
          <Skeleton tone="subtle" className="h-3.5 w-36" />
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <WorkspaceAppCardSkeleton primary />
          <WorkspaceAppCardSkeleton />
        </div>

        <div className="mt-7 mb-3 flex items-center justify-between">
          <Skeleton className="h-3.5 w-44" />
          <Skeleton tone="brand" className="h-3.5 w-28" />
        </div>
        <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)]">
          <WorkspaceRecentStudiesSkeleton rows={3} />
        </div>
      </main>
    </LoadingRegion>
  );
}

/**
 * 1:1 skeleton for the Portal study cards grid (xl:grid-cols-2).
 */
export function PortalStudyCardsSkeleton({ count = 4 }: { count?: number }) {
  return (
    <LoadingRegion
      label="正在加载授权试验项目…"
      className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2"
    >
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          aria-hidden="true"
          className="flex flex-col justify-between rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-5"
        >
          <div>
            <Skeleton className="h-5 w-4/5" />
            <div className="mt-2.5 flex flex-wrap items-center gap-2">
              <Skeleton className="h-6 w-24" />
              <Skeleton tone="brand" className="h-6 w-20" />
              <Skeleton tone="subtle" className="h-6 w-28" />
            </div>
            <div className="mt-3.5 grid grid-cols-2 gap-x-4 gap-y-3 border-t border-[var(--border-subtle)] pt-3">
              {Array.from({ length: 4 }).map((__, cellIdx) => (
                <div key={cellIdx} className="space-y-1.5">
                  <Skeleton tone="subtle" className="h-3 w-14" />
                  <Skeleton className="h-3.5 w-4/5" />
                </div>
              ))}
            </div>
          </div>
          <div className="mt-4 flex items-center justify-between gap-3 border-t border-[var(--border-subtle)] pt-3">
            <div className="flex items-center gap-3">
              <Skeleton tone="subtle" className="h-4 w-14" />
              <Skeleton tone="subtle" className="h-4 w-14" />
              <Skeleton tone="subtle" className="h-4 w-14" />
            </div>
            <Skeleton radius="md" tone="brand" className="h-8 w-24" />
          </div>
        </div>
      ))}
    </LoadingRegion>
  );
}

/**
 * Full-page 1:1 skeleton for /portal (52px topbar + 248px left sidebar + right project cards grid).
 */
export function PortalPageSkeleton({ label = "正在加载项目 Portal…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="relative grid min-h-[100dvh] grid-rows-[52px_1fr] bg-[var(--bg-canvas)] text-[var(--ink-primary)]"
    >
      <TopProgressBar fixed />
      <header className="sticky top-0 z-20 flex h-[52px] items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-surface)] px-4 sm:px-5">
        <div className="flex items-center gap-2.5">
          <BrandIcon size={28} />
          <Skeleton className="h-4 w-24" />
          <span aria-hidden="true" className="text-[var(--border-strong)]">/</span>
          <Skeleton tone="subtle" className="h-4 w-24" />
        </div>
        <div className="flex items-center gap-2.5">
          <Skeleton tone="subtle" className="hidden h-4 w-36 md:block" />
          <Skeleton radius="md" className="h-8 w-24" />
          <Skeleton radius="md" tone="subtle" className="h-8 w-16" />
        </div>
      </header>

      <div className="grid min-h-0 grid-cols-1 lg:grid-cols-[248px_1fr]">
        <aside
          aria-hidden="true"
          className="flex flex-col gap-3.5 border-b border-[var(--border)] bg-[var(--bg-surface)] p-3.5 lg:border-r lg:border-b-0"
        >
          <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-toolbar)] p-3">
            <div className="flex items-center gap-2.5">
              <Skeleton radius="full" className="h-9 w-9 shrink-0" />
              <div className="min-w-0 flex-1 space-y-1.5">
                <Skeleton className="h-4 w-20" />
                <Skeleton tone="subtle" className="h-3 w-32" />
              </div>
            </div>
            <div className="mt-2.5 flex items-center gap-1.5 border-t border-[var(--border-subtle)] pt-2">
              <Skeleton tone="brand" className="h-5 w-16" />
              <Skeleton tone="subtle" className="h-4 w-24" />
            </div>
          </div>

          <div className="space-y-1.5">
            <Skeleton tone="subtle" className="mx-2 h-3 w-16" />
            <div className="grid grid-cols-2 gap-1.5 lg:grid-cols-1">
              <Skeleton radius="md" tone="brand" className="h-[52px] w-full" />
              <Skeleton radius="md" tone="subtle" className="h-[52px] w-full" />
            </div>
          </div>

          <div className="mt-auto hidden flex-col gap-2 border-t border-[var(--border-subtle)] pt-3 lg:flex">
            <Skeleton tone="subtle" className="mx-2 h-3 w-20" />
            <Skeleton radius="md" tone="subtle" className="h-8 w-full" />
            <Skeleton radius="md" tone="subtle" className="h-8 w-full" />
            <Skeleton radius="md" className="mt-1 h-8 w-full" />
          </div>
        </aside>

        <main className="min-w-0 p-4 sm:p-6">
          <div className="mx-auto max-w-[1200px]">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-2">
                <Skeleton className="h-6 w-44" />
                <Skeleton tone="subtle" className="h-4 w-80 max-w-full" />
              </div>
              <Skeleton radius="md" tone="brand" className="h-8 w-28" />
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-2.5">
              <Skeleton radius="md" className="h-9 min-w-[240px] flex-1" />
              <Skeleton radius="md" tone="subtle" className="h-9 w-36" />
              <Skeleton radius="md" tone="subtle" className="h-9 w-36" />
            </div>

            <div className="mt-3 flex items-center justify-between">
              <Skeleton tone="subtle" className="h-3.5 w-40" />
              <Skeleton tone="subtle" className="hidden h-3.5 w-56 sm:block" />
            </div>

            <PortalStudyCardsSkeleton count={4} />
          </div>
        </main>
      </div>
    </LoadingRegion>
  );
}

/**
 * Full-page 1:1 skeleton for /login (52%/48% split matching LoginPageInner).
 */
export function LoginPageSkeleton({ label = "正在加载登录页…" }: { label?: string }) {
  return (
    <LoadingRegion
      label={label}
      className="relative grid min-h-[100dvh] w-full grid-cols-1 bg-[var(--bg-surface)] lg:grid-cols-[52%_48%]"
    >
      <TopProgressBar fixed />
      <section
        aria-hidden="true"
        className="relative hidden min-h-[100dvh] flex-col justify-center overflow-hidden bg-gradient-to-br from-[#eff5ff] via-[#e7f0fe] to-[#eef2ff] px-14 pb-16 lg:flex xl:px-20"
      >
        <div className="max-w-[520px] space-y-5">
          <div className="flex items-center gap-3">
            <BrandIcon size={38} className="rounded-[10px]" />
            <Skeleton tone="brand" className="h-6 w-44" />
          </div>
          <Skeleton tone="brand" className="h-8 w-4/5" />
          <div className="space-y-2.5 pt-4">
            <Skeleton className="h-4 w-11/12" />
            <Skeleton tone="subtle" className="h-4 w-4/5" />
          </div>
        </div>
      </section>

      <section
        aria-hidden="true"
        className="flex min-h-[100dvh] flex-col justify-between bg-[var(--bg-surface)] px-5 py-6 sm:px-14 sm:py-7"
      >
        <div className="flex items-center justify-between lg:justify-end">
          <div className="flex items-center gap-2 lg:hidden">
            <BrandIcon size={28} />
            <Skeleton className="h-4 w-24" />
          </div>
          <Skeleton tone="subtle" className="h-4 w-14" />
        </div>

        <div className="mx-auto my-auto w-full max-w-[360px] py-10">
          <div className="mb-10 flex items-center justify-center gap-3.5">
            <BrandIcon size={46} className="rounded-[12px]" />
            <div className="space-y-2">
              <Skeleton className="h-6 w-36" />
              <Skeleton tone="subtle" className="h-3 w-32" />
            </div>
          </div>

          <div className="flex items-center gap-7 border-b border-[var(--border-subtle)] pb-2.5">
            <Skeleton className="h-4 w-16" />
            <Skeleton tone="subtle" className="h-4 w-16" />
          </div>

          <div className="mt-7 space-y-6">
            <div className="space-y-2 border-b border-[var(--border-strong)] pb-2.5">
              <Skeleton tone="subtle" className="h-3 w-10" />
              <Skeleton className="h-5 w-48" />
            </div>
            <div className="space-y-2 border-b border-[var(--border-strong)] pb-2.5">
              <Skeleton tone="subtle" className="h-3 w-10" />
              <Skeleton className="h-5 w-36" />
            </div>
            <Skeleton radius="full" tone="brand" className="mt-2 h-11 w-full" />
            <div className="flex items-center justify-between pt-0.5">
              <Skeleton tone="subtle" className="h-3.5 w-16" />
              <Skeleton tone="subtle" className="h-3.5 w-20" />
            </div>
          </div>
        </div>

        <div className="flex flex-col items-center gap-2">
          <Skeleton tone="subtle" className="h-3 w-72 max-w-full" />
          <Skeleton tone="subtle" className="h-3 w-52 max-w-full" />
        </div>
      </section>
    </LoadingRegion>
  );
}
