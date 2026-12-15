"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { BrandIcon } from "@/components/ui/brand-logo";
import {
  ArrowLeftIcon,
  AuditIcon,
  PortalIcon,
  ReportIcon,
  ReviewIcon,
  SettingsIcon,
  StudyIcon,
} from "@/components/ui/icons";
import { logoutApi, type ApiStudy } from "@/lib/api-client";
import { buildStudyHref } from "@/lib/portal-context";
import { useAuthGuard } from "@/lib/use-auth-guard";

interface NavItem {
  href: string;
  label: string;
  matchPrefix: string;
  icon: ReactNode;
  carryStudyId?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { href: "/portal", label: "Portal", matchPrefix: "/portal", icon: <PortalIcon /> },
  {
    href: "/cases",
    label: "复核",
    matchPrefix: "/cases",
    icon: <ReviewIcon />,
    carryStudyId: true,
  },
  {
    href: "/reports",
    label: "报告",
    matchPrefix: "/reports",
    icon: <ReportIcon />,
    carryStudyId: true,
  },
  {
    href: "/studies",
    label: "项目",
    matchPrefix: "/studies",
    icon: <StudyIcon />,
    carryStudyId: true,
  },
  {
    href: "/audit",
    label: "审计",
    matchPrefix: "/audit",
    icon: <AuditIcon />,
    carryStudyId: true,
  },
];

export interface StudyContextConfig {
  studies: ApiStudy[];
  activeStudyId: string;
  onSelectStudy: (studyId: string) => void;
  portalTab?: "review" | "reports";
  allowAllStudies?: boolean;
  allStudiesLabel?: string;
}

interface AppShellProps {
  topBar: ReactNode;
  children: ReactNode;
  fullHeight?: boolean;
  studyContext?: StudyContextConfig;
  railStudyId?: string;
}

export function AppShell({
  topBar,
  children,
  fullHeight = false,
  studyContext,
  railStudyId,
}: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { authState, user } = useAuthGuard();

  if (authState !== "authenticated" || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)] text-[13px] text-[var(--ink-muted)]">
        {authState === "checking" ? "正在核验登录态…" : "未登录，正在跳转至登录页…"}
      </div>
    );
  }

  const effectiveStudyId = studyContext?.activeStudyId || railStudyId || "";
  const avatarChar = user.full_name.slice(0, 1) || "U";
  const avatarTitle = `${user.full_name} · ${user.role_label}（${user.tenant_name}）`;
  const isTenantPage = pathname === "/tenant" || pathname.startsWith("/tenant/");
  const portalHref = studyContext?.portalTab === "reports" ? "/portal?tab=reports" : "/portal";

  const handleLogout = async () => {
    await logoutApi();
    router.replace("/login");
  };

  const resolveNavHref = (item: NavItem): string => {
    if (item.carryStudyId && effectiveStudyId) {
      return buildStudyHref(item.href, effectiveStudyId);
    }
    return item.href;
  };

  return (
    <div
      className={`flex flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)] md:grid md:grid-cols-[64px_1fr] ${
        fullHeight ? "h-[100dvh] overflow-hidden" : "min-h-[100dvh]"
      }`}
    >
      {/* Desktop Left 64px Icon Rail (md+) */}
      <aside
        aria-label="主导航"
        className="hidden flex-col items-center gap-3.5 border-r border-[var(--rail-border)] bg-[var(--rail-bg)] pt-3.5 pb-4 text-slate-200 md:flex"
      >
        <Link
          href="/workspace"
          aria-label="返回我的工作台"
          title="CRA-ssistant · 返回我的工作台"
          className="transition-transform duration-[var(--dur-fast)] hover:scale-105"
        >
          <BrandIcon size={36} />
        </Link>

        <nav className="flex w-full flex-col items-center gap-1.5">
          {NAV_ITEMS.map((item, idx) => {
            const active =
              pathname === item.href ||
              pathname.startsWith(`${item.matchPrefix}/`) ||
              (item.href === "/cases" && pathname === "/");
            return (
              <div key={item.href} className="flex w-full flex-col items-center">
                <Link
                  href={resolveNavHref(item)}
                  aria-current={active ? "page" : undefined}
                  className={`relative flex w-12 flex-col items-center gap-1 rounded-[var(--radius-lg)] py-2 text-[11.5px] transition-colors duration-[var(--dur-fast)] ${
                    active
                      ? "bg-[var(--rail-active-bg)] font-semibold text-white"
                      : "text-[var(--rail-muted)] hover:text-slate-100"
                  }`}
                >
                  {active && (
                    <span className="absolute top-2.5 bottom-2.5 -left-2 w-[3px] rounded-r bg-[var(--rail-active-bar)]" />
                  )}
                  {item.icon}
                  <span>{item.label}</span>
                </Link>
                {idx === 0 && <span className="my-1 h-px w-7 bg-[var(--rail-border)]" />}
              </div>
            );
          })}
        </nav>

        <div className="mt-auto flex flex-col items-center gap-3">
          <Link
            href="/tenant"
            title="租户与账号管理"
            aria-current={isTenantPage ? "page" : undefined}
            className={`relative flex h-9 w-9 items-center justify-center rounded-[var(--radius-lg)] transition-colors ${
              isTenantPage
                ? "bg-[var(--rail-active-bg)] text-white"
                : "text-[var(--rail-muted)] hover:text-white"
            }`}
          >
            {isTenantPage && (
              <span className="absolute top-2 bottom-2 -left-3.5 w-[3px] rounded-r bg-[var(--rail-active-bar)]" />
            )}
            <SettingsIcon />
          </Link>
          <button
            type="button"
            onClick={() => void handleLogout()}
            title={`${avatarTitle}（点击退出登录）`}
            className="flex h-[34px] w-[34px] cursor-pointer items-center justify-center rounded-full bg-[#1e3a8a] text-[13px] font-semibold text-[var(--brand-soft)] hover:bg-rose-700 hover:text-white"
          >
            {avatarChar}
          </button>
        </div>
      </aside>

      {/* Main Column (52px Single-Row Header + Main Area) */}
      <div
        className={`flex min-h-0 flex-1 flex-col md:grid md:grid-rows-[52px_1fr] ${
          fullHeight ? "overflow-hidden" : ""
        }`}
      >
        <header className="flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2 md:h-[52px] md:flex-nowrap md:gap-3 md:px-[18px] md:py-0">
          {studyContext && (
            <div className="flex min-w-0 shrink items-center gap-2">
              <Link
                href={portalHref}
                className="inline-flex h-[30px] shrink-0 items-center gap-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-toolbar)] px-2.5 text-[12px] font-semibold text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:bg-[var(--bg-selected)] hover:text-[var(--brand)]"
              >
                <ArrowLeftIcon width={13} height={13} />
                <span className="hidden sm:inline">项目 Portal</span>
                <span className="sm:hidden">Portal</span>
              </Link>

              {(studyContext.studies.length > 0 || studyContext.allowAllStudies) && (
                <>
                  <span className="hidden text-[var(--border-strong)] sm:inline">/</span>
                  <select
                    aria-label="切换当前试验项目"
                    value={studyContext.activeStudyId}
                    onChange={(e) => studyContext.onSelectStudy(e.target.value)}
                    className="font-mono-num h-[30px] max-w-[175px] cursor-pointer truncate rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] px-2 text-[12px] font-semibold text-[var(--ink-primary)] outline-none transition-colors hover:border-[var(--brand)] focus:border-[var(--brand)] sm:max-w-[260px] lg:max-w-[300px]"
                  >
                    {studyContext.allowAllStudies && (
                      <option value="">{studyContext.allStudiesLabel ?? "全部授权项目"}</option>
                    )}
                    {!studyContext.allowAllStudies &&
                      studyContext.activeStudyId &&
                      !studyContext.studies.some((s) => s.id === studyContext.activeStudyId) && (
                        <option value={studyContext.activeStudyId}>未授权项目</option>
                      )}
                    {studyContext.studies.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.code} · {s.name}
                      </option>
                    ))}
                  </select>
                </>
              )}

              <span className="hidden h-4 w-px bg-[var(--border)] md:inline-block" />
            </div>
          )}

          <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 md:flex-nowrap md:gap-3">
            {topBar}
          </div>

          {/* Mobile Compact Logout Avatar */}
          <button
            type="button"
            onClick={() => void handleLogout()}
            title={`${avatarTitle}（点击退出登录）`}
            aria-label="退出登录"
            className="flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[#1e3a8a] text-[12px] font-semibold text-[var(--brand-soft)] hover:bg-rose-700 hover:text-white md:hidden"
          >
            {avatarChar}
          </button>
        </header>
        <main className={fullHeight ? "min-h-0 flex-1 overflow-hidden" : "min-h-0 flex-1"}>
          {children}
        </main>
      </div>

      {/* Mobile Bottom Tab Navigation (< md) */}
      <nav
        aria-label="移动端主导航"
        className="safe-pb grid shrink-0 grid-cols-5 border-t border-[var(--rail-border)] bg-[var(--rail-bg)] text-slate-200 md:hidden"
      >
        {NAV_ITEMS.map((item) => {
          const active =
            pathname === item.href ||
            pathname.startsWith(`${item.matchPrefix}/`) ||
            (item.href === "/cases" && pathname === "/");
          return (
            <Link
              key={item.href}
              href={resolveNavHref(item)}
              aria-current={active ? "page" : undefined}
              className={`relative flex min-h-[54px] flex-col items-center justify-center gap-0.5 py-1.5 text-[11px] transition-colors ${
                active ? "font-semibold text-white" : "text-[var(--rail-muted)]"
              }`}
            >
              {active && (
                <span className="absolute top-0 right-4 left-4 h-[2.5px] rounded-b bg-[var(--rail-active-bar)]" />
              )}
              {item.icon}
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
