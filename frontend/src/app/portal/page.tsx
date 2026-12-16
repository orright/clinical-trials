"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";

import { PortalStudyCard, type PortalTabMode } from "@/components/portal/portal-study-card";
import { BrandIcon } from "@/components/ui/brand-logo";
import { Button } from "@/components/ui/button";
import {
  ArrowLeftIcon,
  AuditIcon,
  LogoutIcon,
  ReportIcon,
  ReviewIcon,
  SearchIcon,
  StudyIcon,
  TenantIcon,
} from "@/components/ui/icons";
import {
  AuthBrandTransition,
  PortalPageSkeleton,
  PortalStudyCardsSkeleton,
} from "@/components/ui/page-loading";
import { Skeleton, TopProgressBar } from "@/components/ui/skeleton";
import { ApiError, fetchStudiesApi, logoutApi, type ApiStudy } from "@/lib/api-client";
import {
  buildStudyHref,
  canManageStudies,
  canManageTenant,
  canViewAudit,
  isReadOnlyAuditor,
  recordRecentStudy,
  resolveStudyPi,
} from "@/lib/portal-context";
import { useAuthGuard } from "@/lib/use-auth-guard";

type FilterOption = "all" | "active_work" | "published";
type SortOption = "activity" | "code" | "pending";

function PortalPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { authState, user } = useAuthGuard();

  const rawTab = searchParams.get("tab");
  const mode: PortalTabMode = rawTab === "reports" ? "reports" : "review";

  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [filterBy, setFilterBy] = useState<FilterOption>("all");
  const [sortBy, setSortBy] = useState<SortOption>("activity");

  useEffect(() => {
    if (authState !== "authenticated" || !user) return;
    let cancelled = false;
    setLoading(true);
    setErrorMsg(null);
    void (async () => {
      try {
        const list = await fetchStudiesApi();
        if (!cancelled) setStudies(list);
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof ApiError ? err.message : "加载试验项目列表失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authState, user]);

  const filteredStudies = useMemo(() => {
    const kw = searchTerm.trim().toLowerCase();
    const list = studies.filter((s) => {
      if (kw) {
        const haystack = [
          s.name,
          s.code,
          s.sponsor_name ?? "",
          s.tenant_name ?? "",
          resolveStudyPi(s),
          s.principal_investigator ?? "",
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(kw)) return false;
      }
      if (filterBy === "published") {
        if (!s.active_version_label && !s.active_protocol_version) return false;
      } else if (filterBy === "active_work") {
        if (mode === "review") {
          const activeCount =
            (s.case_stats?.pending_cases ?? 0) + (s.case_stats?.in_review_cases ?? 0);
          if (activeCount <= 0) return false;
        } else if ((s.case_stats?.report_ready_cases ?? 0) <= 0) {
          return false;
        }
      }
      return true;
    });

    return [...list].sort((a, b) => {
      if (sortBy === "code") return a.code.localeCompare(b.code);
      if (sortBy === "pending") {
        const aScore =
          mode === "review"
            ? (a.case_stats?.pending_cases ?? 0) + (a.case_stats?.in_review_cases ?? 0)
            : (a.case_stats?.report_ready_cases ?? 0);
        const bScore =
          mode === "review"
            ? (b.case_stats?.pending_cases ?? 0) + (b.case_stats?.in_review_cases ?? 0)
            : (b.case_stats?.report_ready_cases ?? 0);
        return bScore - aScore || a.code.localeCompare(b.code);
      }
      const aTime = a.case_stats?.latest_activity_at ?? "";
      const bTime = b.case_stats?.latest_activity_at ?? "";
      return bTime.localeCompare(aTime) || a.code.localeCompare(b.code);
    });
  }, [studies, searchTerm, filterBy, sortBy, mode]);

  if (authState !== "authenticated" || !user) {
    if (authState === "checking") {
      return <PortalPageSkeleton label="正在核验登录态…" />;
    }
    return <AuthBrandTransition label="未登录，正在跳转至登录页…" />;
  }

  const switchMode = (nextMode: PortalTabMode) => {
    setFilterBy("all");
    router.replace(`/portal?tab=${nextMode}`);
  };

  const handleOpenStudy = (study: ApiStudy) => {
    recordRecentStudy(user.id, study.id, mode);
    const targetPath = mode === "reports" ? "/reports" : "/cases";
    router.push(buildStudyHref(targetPath, study.id));
  };

  const handleLogout = async () => {
    await logoutApi();
    router.replace("/login");
  };

  const totalActionableCases = studies.reduce(
    (sum, s) => sum + (s.case_stats?.pending_cases ?? 0) + (s.case_stats?.in_review_cases ?? 0),
    0,
  );
  const totalReportReady = studies.reduce(
    (sum, s) => sum + (s.case_stats?.report_ready_cases ?? 0),
    0,
  );

  const showStudiesLink = canManageStudies(user);
  const showTenantLink = canManageTenant(user);
  const showAuditLink = canViewAudit(user);
  const readOnlyAuditor = isReadOnlyAuditor(user);
  const avatarChar = user.full_name.slice(0, 1) || "U";

  const userScopeHint = user.is_tenant_admin
    ? "当前租户全部试验项目"
    : readOnlyAuditor
      ? "只读审计 · 零原件视图"
      : studies.every((s) => s.is_study_wide_scope)
        ? "全项目作用域"
        : `授权中心：${
            Array.from(new Set(studies.flatMap((s) => s.sites.map((site) => site.code)))).join(
              "、",
            ) || "按中心隔离"
          }`;

  return (
    <div className="relative grid min-h-[100dvh] grid-rows-[52px_1fr] bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      {loading && <TopProgressBar fixed />}
      {/* Portal Top Header (52px) */}
      <header className="sticky top-0 z-20 flex h-[52px] items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-surface)] px-4 sm:px-5">
        <Link
          href="/workspace"
          className="flex min-w-0 items-center gap-2.5 text-[var(--ink-primary)] transition-opacity hover:opacity-85"
        >
          <BrandIcon size={28} />
          <span className="text-[14.5px] font-bold tracking-tight">CRA-ssistant</span>
          <span className="text-[var(--border-strong)]">/</span>
          <span className="truncate text-[13px] font-semibold text-[var(--ink-secondary)]">
            入组审核 Portal
          </span>
        </Link>

        <div className="flex items-center gap-2.5 text-[12px]">
          <span className="hidden text-[var(--ink-secondary)] md:inline">
            租户：<strong className="font-semibold text-[var(--ink-primary)]">{user.tenant_name}</strong>
          </span>
          <Link
            href="/workspace"
            className="inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 font-semibold text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-toolbar)]"
          >
            <ArrowLeftIcon />
            <span>切换应用</span>
          </Link>
          <button
            type="button"
            onClick={() => void handleLogout()}
            title="退出登录"
            className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)] px-2.5 font-medium text-[var(--ink-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)]"
          >
            <LogoutIcon />
            <span className="hidden sm:inline">退出</span>
          </button>
        </div>
      </header>

      {/* Portal 2-Column Body */}
      <div className="grid min-h-0 grid-cols-1 lg:grid-cols-[248px_1fr]">
        {/* Left Sidebar */}
        <aside
          aria-label="Portal 模块导航"
          className="flex flex-col gap-3.5 border-b border-[var(--border)] bg-[var(--bg-surface)] p-3.5 lg:border-r lg:border-b-0"
        >
          {/* User Identity Card */}
          <div className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-toolbar)] p-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[var(--rail-bg)] text-[13px] font-bold text-[var(--brand-soft)]">
                {avatarChar}
              </div>
              <div className="min-w-0">
                <div className="truncate text-[14px] font-bold text-[var(--ink-primary)]">
                  {user.full_name}
                </div>
                <div
                  title={user.email}
                  className="font-mono-num mt-0.5 truncate text-[11.5px] text-[var(--ink-muted)]"
                >
                  {user.email}
                </div>
              </div>
            </div>
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-[var(--border-subtle)] pt-2 text-[11.5px] text-[var(--ink-secondary)]">
              <span className="rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
                {user.role_label}
              </span>
              <span className="truncate">{userScopeHint}</span>
            </div>
          </div>

          {/* Primary Module Navigation */}
          <div>
            <div className="mb-1.5 px-2 text-[11px] font-bold tracking-wider text-[var(--ink-muted)] uppercase">
              审核工作区
            </div>
            <nav className="grid grid-cols-2 gap-1.5 lg:grid-cols-1">
              <button
                type="button"
                onClick={() => switchMode("review")}
                className={`flex w-full cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-md)] px-3 py-2.5 text-left transition-colors ${
                  mode === "review"
                    ? "bg-[var(--bg-selected)] font-bold text-[var(--brand)] shadow-[inset_3px_0_0_var(--brand)]"
                    : "text-[var(--ink-secondary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  <ReviewIcon width={18} height={18} className="shrink-0" />
                  <span className="min-w-0">
                    <span className="block text-[13px]">数据审核</span>
                    <span className="hidden text-[11px] font-normal text-[var(--ink-muted)] lg:block">
                      受试者筛查复核
                    </span>
                  </span>
                </span>
                {loading ? (
                  <Skeleton radius="full" tone="subtle" className="h-5 w-7 shrink-0" />
                ) : (
                  <span className="font-mono-num shrink-0 rounded-full border border-[var(--border)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-semibold text-[var(--ink-secondary)]">
                    {totalActionableCases}
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => switchMode("reports")}
                className={`flex w-full cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-md)] px-3 py-2.5 text-left transition-colors ${
                  mode === "reports"
                    ? "bg-[var(--bg-selected)] font-bold text-[var(--brand)] shadow-[inset_3px_0_0_var(--brand)]"
                    : "text-[var(--ink-secondary)] hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2.5">
                  <ReportIcon width={18} height={18} className="shrink-0" />
                  <span className="min-w-0">
                    <span className="block text-[13px]">审核报表</span>
                    <span className="hidden text-[11px] font-normal text-[var(--ink-muted)] lg:block">
                      报告预览与归档
                    </span>
                  </span>
                </span>
                {loading ? (
                  <Skeleton radius="full" tone="subtle" className="h-5 w-7 shrink-0" />
                ) : (
                  <span className="font-mono-num shrink-0 rounded-full border border-[var(--border)] bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-semibold text-[var(--ink-secondary)]">
                    {totalReportReady}
                  </span>
                )}
              </button>
            </nav>
          </div>

          {/* Role-Gated Governance Shortcuts + Return to Workspace */}
          <div className="mt-auto hidden flex-col gap-1 border-t border-[var(--border-subtle)] pt-3 lg:flex">
            {(showStudiesLink || showTenantLink || showAuditLink) && (
              <div className="mb-1 px-2 text-[11px] font-bold tracking-wider text-[var(--ink-muted)] uppercase">
                快捷治理入口
              </div>
            )}
            {showStudiesLink && (
              <Link
                href="/studies"
                className="flex items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-[12px] font-medium text-[var(--ink-secondary)] transition-colors hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
              >
                <StudyIcon width={16} height={16} />
                <span>项目与标准配置</span>
              </Link>
            )}
            {showTenantLink && (
              <Link
                href="/tenant"
                className="flex items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-[12px] font-medium text-[var(--ink-secondary)] transition-colors hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
              >
                <TenantIcon width={16} height={16} />
                <span>租户与账号管理</span>
              </Link>
            )}
            {showAuditLink && (
              <Link
                href="/audit"
                className="flex items-center gap-2 rounded-[var(--radius-md)] px-2.5 py-2 text-[12px] font-medium text-[var(--ink-secondary)] transition-colors hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
              >
                <AuditIcon width={16} height={16} />
                <span>合规审计中心</span>
              </Link>
            )}
            <Link
              href="/workspace"
              className="mt-1 flex items-center gap-2 rounded-[var(--radius-md)] border border-[var(--border-subtle)] bg-[var(--bg-toolbar)] px-2.5 py-2 text-[12px] font-semibold text-[var(--ink-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--ink-primary)]"
            >
              <ArrowLeftIcon />
              <span>返回我的工作台</span>
            </Link>
          </div>
        </aside>

        {/* Right Main Content */}
        <main className="min-w-0 p-4 sm:p-6">
          <div className="mx-auto max-w-[1200px]">
            {/* Header Row */}
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h1 className="text-[18px] font-bold tracking-tight text-[var(--ink-primary)]">
                  {mode === "review" ? "数据审核 · 项目列表" : "审核报表 · 项目列表"}
                </h1>
                <p className="mt-1 text-[12.5px] text-[var(--ink-secondary)]">
                  {mode === "review"
                    ? "请选择临床试验项目，进入该项目受试者筛查队列与原稿溯源复核工作台。"
                    : "请选择临床试验项目，直接进入该项目的筛选期入选评估报告中心预览并导出 PDF / Markdown / JSON。"}
                </p>
              </div>
              {user.is_tenant_admin && (
                <Link href="/studies?create=1">
                  <Button variant="primary" size="sm">
                    + 新建试验项目
                  </Button>
                </Link>
              )}
            </div>

            {/* Search & Filter Toolbar */}
            <div className="mt-4 flex flex-wrap items-center gap-2.5">
              <div className="relative min-w-[240px] flex-1">
                <SearchIcon className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-[var(--ink-muted)]" />
                <input
                  type="search"
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="搜索项目名称、方案编号、申办方或主要研究员…"
                  className="h-9 w-full rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] pr-3 pl-9 text-[13px] text-[var(--ink-primary)] outline-none focus:border-[var(--brand)]"
                />
              </div>

              <select
                aria-label="筛选试验项目"
                value={filterBy}
                onChange={(e) => setFilterBy(e.target.value as FilterOption)}
                className="h-9 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12.5px] text-[var(--ink-primary)] outline-none focus:border-[var(--brand)]"
              >
                <option value="all">全部授权项目</option>
                <option value="active_work">
                  {mode === "review" ? "仅看有待审核/审核中" : "仅看已有可导出报告"}
                </option>
                <option value="published">仅看已发布标准</option>
              </select>

              <select
                aria-label="排序方式"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as SortOption)}
                className="h-9 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12.5px] text-[var(--ink-primary)] outline-none focus:border-[var(--brand)]"
              >
                <option value="activity">按最近活跃排序</option>
                <option value="code">按方案编号排序</option>
                <option value="pending">
                  {mode === "review" ? "按待处理例数排序" : "按报告数量排序"}
                </option>
              </select>
            </div>

            {/* Summary Strip */}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[12px] text-[var(--ink-muted)]">
              {loading ? (
                <Skeleton tone="subtle" className="h-4 w-40" />
              ) : (
                <span>
                  共展示{" "}
                  <strong className="font-mono-num font-semibold text-[var(--ink-primary)]">
                    {filteredStudies.length}
                  </strong>{" "}
                  / {studies.length} 个授权试验项目
                </span>
              )}
              <span>所有统计均严格按当前账号授权中心聚合（零 PHI 视图）</span>
            </div>

            {errorMsg && (
              <div className="mt-3 rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-4 py-2.5 text-[12.5px] font-semibold text-[var(--fail-ink)]">
                {errorMsg}
              </div>
            )}

            {/* Project Cards Grid */}
            {loading ? (
              <PortalStudyCardsSkeleton count={4} />
            ) : filteredStudies.length === 0 ? (
              <div className="cra-content-enter mt-6 rounded-[var(--radius-lg)] border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-6 py-14 text-center">
                <div className="text-[14.5px] font-bold text-[var(--ink-primary)]">
                  {studies.length === 0
                    ? "当前账号尚未分配任何试验项目"
                    : "未找到符合筛选条件的试验项目"}
                </div>
                <p className="mt-1.5 text-[12.5px] text-[var(--ink-muted)]">
                  {studies.length === 0
                    ? "请联系租户管理员在「项目与标准配置」中为您开通试验项目与中心授权。"
                    : "请尝试清空搜索关键词或切换筛选条件。"}
                </p>
                {studies.length > 0 && (
                  <Button
                    variant="secondary"
                    size="sm"
                    className="mt-4"
                    onClick={() => {
                      setSearchTerm("");
                      setFilterBy("all");
                    }}
                  >
                    重置筛选条件
                  </Button>
                )}
              </div>
            ) : (
              <div className="cra-content-enter mt-4 grid grid-cols-1 gap-4 xl:grid-cols-2">
                {filteredStudies.map((study) => (
                  <PortalStudyCard
                    key={study.id}
                    study={study}
                    user={user}
                    mode={mode}
                    onOpen={handleOpenStudy}
                  />
                ))}
              </div>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}

export default function PortalPage() {
  return (
    <Suspense fallback={<PortalPageSkeleton />}>
      <PortalPageInner />
    </Suspense>
  );
}
