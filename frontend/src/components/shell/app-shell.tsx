"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { BrandIcon } from "@/components/ui/brand-logo";
import {
  ArrowLeftIcon,
  AuditIcon,
  LogoutIcon,
  PortalIcon,
  ReportIcon,
  ReviewIcon,
  SettingsIcon,
  StudyIcon,
} from "@/components/ui/icons";
import { logoutApi, type ApiStudy, type ApiUserProfile } from "@/lib/api-client";
import {
  buildStudyHref,
  canManageStudies,
  canManageTenant,
  canViewAudit,
} from "@/lib/portal-context";
import { useAuthGuard } from "@/lib/use-auth-guard";

interface NavItem {
  href: string;
  label: string;
  matchPrefix: string;
  icon: ReactNode;
  carryStudyId?: boolean;
  isVisible?: (user: ApiUserProfile) => boolean;
}

const TOP_NAV_ITEMS: NavItem[] = [
  {
    href: "/cases",
    label: "复核",
    matchPrefix: "/cases",
    icon: <ReviewIcon width={15} height={15} />,
    carryStudyId: true,
  },
  {
    href: "/reports",
    label: "报告",
    matchPrefix: "/reports",
    icon: <ReportIcon width={15} height={15} />,
    carryStudyId: true,
  },
  {
    href: "/studies",
    label: "项目",
    matchPrefix: "/studies",
    icon: <StudyIcon width={15} height={15} />,
    carryStudyId: true,
    isVisible: canManageStudies,
  },
  {
    href: "/audit",
    label: "审计",
    matchPrefix: "/audit",
    icon: <AuditIcon width={15} height={15} />,
    carryStudyId: true,
    isVisible: canViewAudit,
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
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setUserMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!userMenuOpen) return;
    const handlePointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setUserMenuOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [userMenuOpen]);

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
  const showTenantSettings = canManageTenant(user);
  const portalHref = studyContext?.portalTab === "reports" ? "/portal?tab=reports" : "/portal";

  const visibleNavItems = TOP_NAV_ITEMS.filter((item) => !item.isVisible || item.isVisible(user));
  const mobileNavItems: NavItem[] = [
    {
      href: "/portal",
      label: "Portal",
      matchPrefix: "/portal",
      icon: <PortalIcon width={18} height={18} />,
    },
    ...visibleNavItems,
  ];

  const handleLogout = async () => {
    setUserMenuOpen(false);
    await logoutApi();
    router.replace("/login");
  };

  const resolveNavHref = (item: NavItem): string => {
    if (item.carryStudyId && effectiveStudyId) {
      return buildStudyHref(item.href, effectiveStudyId);
    }
    return item.href;
  };

  const isNavActive = (item: NavItem): boolean =>
    pathname === item.href ||
    pathname.startsWith(`${item.matchPrefix}/`) ||
    (item.href === "/cases" && pathname === "/");

  return (
    <div
      className={`flex w-full flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)] ${
        fullHeight ? "h-[100dvh] overflow-hidden" : "min-h-[100dvh]"
      }`}
    >
      {/* 52px Single-Row Global Topbar (Full-Width) */}
      <header className="relative z-30 flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-1.5 md:h-[52px] md:flex-nowrap md:gap-2.5 md:px-4 md:py-0">
        {/* Left: Brand + Project Portal Return & Project Switcher */}
        <div className="flex min-w-0 shrink items-center gap-2">
          <Link
            href="/workspace"
            aria-label="返回我的工作台"
            title="CRA-ssistant · 返回我的工作台"
            className="shrink-0 transition-transform duration-[var(--dur-fast)] hover:scale-105"
          >
            <BrandIcon size={28} />
          </Link>

          {studyContext ? (
            <>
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
                    className="font-mono-num h-[30px] max-w-[155px] cursor-pointer truncate rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-surface)] px-2 text-[12px] font-semibold text-[var(--ink-primary)] outline-none transition-colors hover:border-[var(--brand)] focus:border-[var(--brand)] sm:max-w-[205px] xl:max-w-[245px]"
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
            </>
          ) : (
            railStudyId && (
              <Link
                href="/portal"
                className="inline-flex h-[30px] shrink-0 items-center gap-1 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-toolbar)] px-2.5 text-[12px] font-semibold text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:bg-[var(--bg-selected)] hover:text-[var(--brand)]"
              >
                <ArrowLeftIcon width={13} height={13} />
                <span className="hidden lg:inline">项目 Portal</span>
                <span className="lg:hidden">Portal</span>
              </Link>
            )
          )}
        </div>

        {/* Center: Compact Role-Filtered Horizontal Navigation Tabs (md+) */}
        <nav
          aria-label="主导航"
          className="hidden h-[52px] shrink-0 items-center gap-0.5 border-l border-[var(--border)] pl-2 md:flex"
        >
          {visibleNavItems.map((item) => {
            const active = isNavActive(item);
            return (
              <Link
                key={item.href}
                href={resolveNavHref(item)}
                aria-current={active ? "page" : undefined}
                className={`relative inline-flex h-[52px] shrink-0 items-center gap-1.5 px-2.5 text-[12.5px] whitespace-nowrap transition-colors duration-[var(--dur-fast)] ${
                  active
                    ? "font-semibold text-[var(--brand)]"
                    : "font-medium text-[var(--ink-secondary)] hover:bg-[var(--bg-toolbar)]/75 hover:text-[var(--ink-primary)]"
                }`}
              >
                <span className="hidden lg:inline-flex">{item.icon}</span>
                <span>{item.label}</span>
                {active && (
                  <span className="absolute right-2 bottom-0 left-2 h-[2px] rounded-t bg-[var(--brand)]" />
                )}
              </Link>
            );
          })}
        </nav>

        {/* Page-Specific Action Slot */}
        <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 border-l border-[var(--border-subtle)] pl-2 md:flex-nowrap md:gap-2.5">
          {topBar}
        </div>

        {/* Right: System Status + Tenant Settings (Role-Gated) + User Avatar/Logout Menu */}
        <div className="flex shrink-0 items-center gap-1.5 border-l border-[var(--border)] pl-2.5">
          <div
            title="系统运行正常 · 云端零留存脱敏通道已就绪"
            className="hidden h-7 items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--bg-toolbar)] px-2 text-[11px] font-medium text-[var(--ink-secondary)] xl:inline-flex"
          >
            <span className="h-2 w-2 rounded-full bg-[var(--pass-ink)]" aria-hidden="true" />
            <span className="hidden 2xl:inline">系统正常</span>
          </div>

          {showTenantSettings && (
            <Link
              href="/tenant"
              title="租户与账号管理"
              aria-label="租户与账号管理"
              aria-current={isTenantPage ? "page" : undefined}
              className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-md)] border transition-colors ${
                isTenantPage
                  ? "border-[var(--brand)]/40 bg-[var(--bg-selected)] text-[var(--brand)]"
                  : "border-transparent text-[var(--ink-secondary)] hover:border-[var(--border)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
              }`}
            >
              <SettingsIcon width={16} height={16} />
            </Link>
          )}

          <div ref={menuRef} className="relative">
            <button
              type="button"
              onClick={() => setUserMenuOpen((prev) => !prev)}
              title={avatarTitle}
              aria-label={`账号菜单：${user.full_name}`}
              aria-expanded={userMenuOpen}
              aria-haspopup="menu"
              className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--bg-surface)] py-0.5 pr-2 pl-0.5 transition-colors hover:border-[var(--brand)]/50 hover:bg-[var(--bg-toolbar)]"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[var(--rail-bg)] text-[12px] font-semibold text-[var(--brand-soft)]">
                {avatarChar}
              </span>
              <span className="hidden max-w-[72px] truncate text-[12px] font-semibold text-[var(--ink-primary)] 2xl:inline">
                {user.full_name}
              </span>
              <span className="text-[10px] text-[var(--ink-muted)]" aria-hidden="true">
                {userMenuOpen ? "▴" : "▾"}
              </span>
            </button>

            {userMenuOpen && (
              <div
                role="menu"
                aria-label="当前账号与快捷跳转"
                className="absolute top-full right-0 z-50 mt-1.5 w-64 rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] py-1.5 shadow-[var(--shadow-sheet)]"
              >
                <div className="border-b border-[var(--border-subtle)] px-3.5 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-[13px] font-bold text-[var(--ink-primary)]">
                      {user.full_name}
                    </span>
                    <span className="shrink-0 rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
                      {user.role_label}
                    </span>
                  </div>
                  <div className="font-mono-num mt-0.5 truncate text-[11.5px] text-[var(--ink-muted)]">
                    {user.email}
                  </div>
                  <div className="mt-1 truncate text-[11.5px] text-[var(--ink-secondary)]">
                    租户：{user.tenant_name}
                  </div>
                </div>

                <div className="py-1">
                  <Link
                    href="/workspace"
                    role="menuitem"
                    onClick={() => setUserMenuOpen(false)}
                    className="flex w-full items-center px-3.5 py-2 text-[12.5px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)]"
                  >
                    我的工作台（选 App）
                  </Link>
                  <Link
                    href="/portal"
                    role="menuitem"
                    onClick={() => setUserMenuOpen(false)}
                    className="flex w-full items-center px-3.5 py-2 text-[12.5px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)]"
                  >
                    项目 Portal
                  </Link>
                  {showTenantSettings && (
                    <Link
                      href="/tenant"
                      role="menuitem"
                      onClick={() => setUserMenuOpen(false)}
                      className="flex w-full items-center px-3.5 py-2 text-[12.5px] font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-toolbar)]"
                    >
                      租户与账号管理
                    </Link>
                  )}
                </div>

                <div className="border-t border-[var(--border-subtle)] pt-1">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => void handleLogout()}
                    className="flex w-full cursor-pointer items-center gap-2 px-3.5 py-2 text-left text-[12.5px] font-semibold text-[var(--fail-ink)] hover:bg-[var(--fail-bg)]"
                  >
                    <LogoutIcon width={15} height={15} />
                    <span>退出登录</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      {/* Main Content Area (100% Width) */}
      <main className={fullHeight ? "min-h-0 flex-1 overflow-hidden" : "min-h-0 flex-1"}>
        {children}
      </main>

      {/* Mobile Bottom Tab Navigation (< md) */}
      <nav
        aria-label="移动端主导航"
        className="safe-pb flex shrink-0 border-t border-[var(--border)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] md:hidden"
      >
        {mobileNavItems.map((item) => {
          const active = isNavActive(item);
          return (
            <Link
              key={item.href}
              href={resolveNavHref(item)}
              aria-current={active ? "page" : undefined}
              className={`relative flex min-h-[52px] flex-1 flex-col items-center justify-center gap-0.5 py-1.5 text-[11px] transition-colors ${
                active ? "font-semibold text-[var(--brand)]" : "text-[var(--ink-muted)]"
              }`}
            >
              {active && (
                <span className="absolute top-0 right-4 left-4 h-[2.5px] rounded-b bg-[var(--brand)]" />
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
