"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import {
  AuditIcon,
  OrgIcon,
  ReportIcon,
  ReviewIcon,
  SettingsIcon,
  StudyIcon,
} from "@/components/ui/icons";
import { getAuthSession, type ApiUserProfile } from "@/lib/api-client";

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
  const [user, setUser] = useState<ApiUserProfile | null>(null);

  useEffect(() => {
    const sync = () => setUser(getAuthSession()?.user ?? null);
    sync();
    window.addEventListener("cra-auth-changed", sync);
    return () => window.removeEventListener("cra-auth-changed", sync);
  }, []);

  const avatarChar = user?.full_name?.slice(0, 1) || "林";
  const avatarTitle = user
    ? `${user.full_name} · ${user.role_label}（${user.org_name}）`
    : "林清 · CRA（华东儿童医学中心）";

  return (
    <div
      className={`grid grid-cols-[64px_1fr] bg-[var(--bg-canvas)] text-[var(--ink-primary)] ${
        fullHeight ? "h-screen overflow-hidden" : "min-h-screen"
      }`}
    >
      <aside
        aria-label="主导航"
        className="flex flex-col items-center gap-[18px] border-r border-[var(--rail-border)] bg-[var(--rail-bg)] pt-3.5 pb-4 text-slate-200"
      >
        <Link
          href="/cases"
          aria-label="CRA-ssistant 首页"
          className="flex h-[34px] w-[34px] items-center justify-center rounded-[var(--radius-lg)] bg-[var(--brand)] text-[14px] font-bold tracking-tight text-white"
        >
          CR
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
            href="/login"
            title="账号与角色切换"
            className="flex h-9 w-9 items-center justify-center rounded-[var(--radius-lg)] text-[var(--rail-muted)] hover:text-white"
          >
            <SettingsIcon />
          </Link>
          <Link
            href="/login"
            title={avatarTitle}
            className="flex h-[34px] w-[34px] items-center justify-center rounded-full bg-[#1e3a8a] text-[13px] font-semibold text-[var(--brand-soft)]"
          >
            {avatarChar}
          </Link>
        </div>
      </aside>

      <div
        className={`grid grid-rows-[52px_1fr] ${
          fullHeight ? "h-screen overflow-hidden" : "min-h-screen"
        }`}
      >
        <header className="flex h-[52px] items-center justify-between gap-3.5 border-b border-[var(--border)] bg-[var(--bg-surface)] px-[18px]">
          {topBar}
        </header>
        <main className={fullHeight ? "min-h-0 overflow-hidden" : "min-h-0"}>
          {children}
        </main>
      </div>
    </div>
  );
}
