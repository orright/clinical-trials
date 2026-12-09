"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { BrandIcon } from "@/components/ui/brand-logo";
import {
  AuditIcon,
  OrgIcon,
  ReportIcon,
  ReviewIcon,
  SettingsIcon,
  StudyIcon,
} from "@/components/ui/icons";
import {
  getAuthSession,
  isAccessTokenFresh,
  logoutApi,
  tryRefreshSession,
  type ApiUserProfile,
} from "@/lib/api-client";

interface NavItem {
  href: string;
  label: string;
  matchPrefix: string;
  icon: ReactNode;
}

const NAV_ITEMS: NavItem[] = [
  { href: "/org", label: "机构", matchPrefix: "/org", icon: <OrgIcon /> },
  { href: "/studies", label: "项目", matchPrefix: "/studies", icon: <StudyIcon /> },
  { href: "/cases", label: "复核", matchPrefix: "/cases", icon: <ReviewIcon /> },
  { href: "/reports", label: "报告", matchPrefix: "/reports", icon: <ReportIcon /> },
  { href: "/audit", label: "审计", matchPrefix: "/audit", icon: <AuditIcon /> },
];

interface AppShellProps {
  topBar: ReactNode;
  children: ReactNode;
  fullHeight?: boolean;
}

export function AppShell({ topBar, children, fullHeight = false }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [authState, setAuthState] = useState<"checking" | "authenticated" | "unauthenticated">(
    "checking",
  );
  const [user, setUser] = useState<ApiUserProfile | null>(null);

  useEffect(() => {
    let active = true;

    const redirectToLogin = () => {
      if (!active) return;
      setUser(null);
      setAuthState("unauthenticated");
      const target = pathname && pathname !== "/login" ? pathname : "/cases";
      router.replace(`/login?next=${encodeURIComponent(target)}`);
    };

    const verifySession = async () => {
      const existing = getAuthSession();
      if (existing?.accessToken && isAccessTokenFresh(existing.accessToken)) {
        if (!active) return;
        setUser(existing.user);
        setAuthState("authenticated");
        return;
      }
      const refreshed = await tryRefreshSession();
      if (!active) return;
      if (refreshed?.accessToken && isAccessTokenFresh(refreshed.accessToken)) {
        setUser(refreshed.user);
        setAuthState("authenticated");
      } else {
        redirectToLogin();
      }
    };

    void verifySession();

    const onAuthChanged = () => {
      const latest = getAuthSession();
      if (latest?.accessToken && isAccessTokenFresh(latest.accessToken)) {
        setUser(latest.user);
        setAuthState("authenticated");
      } else {
        redirectToLogin();
      }
    };
    window.addEventListener("cra-auth-changed", onAuthChanged);
    return () => {
      active = false;
      window.removeEventListener("cra-auth-changed", onAuthChanged);
    };
  }, [pathname, router]);

  if (authState !== "authenticated" || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)] text-[13px] text-[var(--ink-muted)]">
        {authState === "checking" ? "正在核验登录态…" : "未登录，正在跳转至登录页…"}
      </div>
    );
  }

  const avatarChar = user.full_name.slice(0, 1) || "U";
  const avatarTitle = `${user.full_name} · ${user.role_label}（${user.org_name}）`;

  const handleLogout = async () => {
    await logoutApi();
    router.replace("/login");
  };

  return (
    <div
      className={`flex flex-col bg-[var(--bg-canvas)] text-[var(--ink-primary)] md:grid md:grid-cols-[64px_1fr] ${
        fullHeight ? "h-[100dvh] overflow-hidden" : "min-h-[100dvh]"
      }`}
    >
      {/* Desktop Left Icon Rail (md+) */}
      <aside
        aria-label="主导航"
        className="hidden flex-col items-center gap-[18px] border-r border-[var(--rail-border)] bg-[var(--rail-bg)] pt-3.5 pb-4 text-slate-200 md:flex"
      >
        <Link
          href="/cases"
          aria-label="CRA-ssistant 首页"
          title="CRA-ssistant 临床入组审核平台"
          className="transition-transform duration-[var(--dur-fast)] hover:scale-105"
        >
          <BrandIcon size={36} />
        </Link>

        <nav className="flex w-full flex-col items-center gap-1.5">
          {NAV_ITEMS.map((item) => {
            const active =
              pathname === item.href ||
              pathname.startsWith(`${item.matchPrefix}/`) ||
              (item.href === "/cases" && pathname === "/");
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`relative flex w-12 flex-col items-center gap-1 rounded-[var(--radius-lg)] py-2 text-[12px] transition-colors duration-[var(--dur-fast)] ${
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
            );
          })}
        </nav>

        <div className="mt-auto flex flex-col items-center gap-3">
          <Link
            href="/org"
            title="机构与账号管理"
            className="flex h-9 w-9 items-center justify-center rounded-[var(--radius-lg)] text-[var(--rail-muted)] hover:text-white"
          >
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

      {/* Main Column (Top Header + Main Area) */}
      <div
        className={`flex min-h-0 flex-1 flex-col md:grid md:grid-rows-[52px_1fr] ${
          fullHeight ? "overflow-hidden" : ""
        }`}
      >
        <header className="flex min-h-[52px] shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--bg-surface)] px-3 py-2 md:h-[52px] md:flex-nowrap md:gap-3.5 md:px-[18px] md:py-0">
          <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 md:flex-nowrap md:gap-3.5">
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
              href={item.href}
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
