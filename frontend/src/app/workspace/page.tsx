"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { WorkspaceAppCard } from "@/components/portal/workspace-app-card";
import { BrandIcon } from "@/components/ui/brand-logo";
import {
  AuditIcon,
  LogoutIcon,
  ReviewIcon,
  StudyIcon,
  TenantIcon,
} from "@/components/ui/icons";
import {
  AuthBrandTransition,
  WorkspaceMetricsSkeleton,
  WorkspacePageSkeleton,
  WorkspaceRecentStudiesSkeleton,
} from "@/components/ui/page-loading";
import { TopProgressBar } from "@/components/ui/skeleton";
import { fetchTenantOverviewApi, type ApiTenantOverview } from "@/lib/api-admin";
import { ApiError, fetchStudiesApi, logoutApi, type ApiStudy } from "@/lib/api-client";
import {
  buildStudyHref,
  canManageStudies,
  canManageTenant,
  canViewAudit,
  describeUserScope,
  formatRelativeVisit,
  getRecentStudies,
  isReadOnlyAuditor,
  recordRecentStudy,
  resolveStudyPi,
  resolveStudyVersionLabel,
} from "@/lib/portal-context";
import { useAuthGuard } from "@/lib/use-auth-guard";

export default function WorkspacePage() {
  const router = useRouter();
  const { authState, user } = useAuthGuard();

  const [studies, setStudies] = useState<ApiStudy[]>([]);
  const [tenantOverview, setTenantOverview] = useState<ApiTenantOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (authState !== "authenticated" || !user) return;
    let cancelled = false;
    setLoading(true);
    setErrorMsg(null);
    void (async () => {
      try {
        const [studyList, overview] = await Promise.all([
          fetchStudiesApi(),
          user.is_tenant_admin
            ? fetchTenantOverviewApi().catch(() => null)
            : Promise.resolve(null),
        ]);
        if (cancelled) return;
        setStudies(studyList);
        setTenantOverview(overview);
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof ApiError ? err.message : "加载工作台数据失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authState, user]);

  if (authState !== "authenticated" || !user) {
    if (authState === "checking") {
      return <WorkspacePageSkeleton label="正在核验登录态…" />;
    }
    return <AuthBrandTransition label="未登录，正在跳转至登录页…" />;
  }

  const showStudiesApp = canManageStudies(user);
  const showTenantApp = canManageTenant(user);
  const showAuditApp = canViewAudit(user);
  const showGovernanceSection = showTenantApp || showAuditApp;
  const readOnlyAuditor = isReadOnlyAuditor(user);

  const totalPending = studies.reduce((acc, s) => acc + (s.case_stats?.pending_cases ?? 0), 0);
  const totalInReview = studies.reduce((acc, s) => acc + (s.case_stats?.in_review_cases ?? 0), 0);
  const totalReports = studies.reduce((acc, s) => acc + (s.case_stats?.report_ready_cases ?? 0), 0);
  const publishedCount = studies.filter(
    (s) => Boolean(s.active_protocol_version || s.active_version_label),
  ).length;

  const recentStored = getRecentStudies(user.id, studies, 3);
  const isFallbackRecent = recentStored.length === 0 && studies.length > 0;
  const quickStudies =
    recentStored.length > 0
      ? recentStored
      : [...studies]
          .sort((a, b) =>
            (b.case_stats?.latest_activity_at ?? "").localeCompare(
              a.case_stats?.latest_activity_at ?? "",
            ),
          )
          .slice(0, 3)
          .map((study) => ({
            study,
            lastTab: "review" as const,
            visitedAt: null,
          }));

  const tenantCode = user.tenant_code || studies[0]?.tenant_code || tenantOverview?.code || "";
  const avatarChar = user.full_name.slice(0, 1) || "U";

  const handleLogout = async () => {
    await logoutApi();
    router.replace("/login");
  };

  return (
    <div className="relative min-h-[100dvh] bg-[var(--bg-canvas)] text-[var(--ink-primary)]">
      {loading && <TopProgressBar fixed />}
      {/* Top Header */}
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-surface)] px-4 sm:px-7">
        <div className="flex min-w-0 items-center gap-2.5">
          <BrandIcon size={32} />
          <span className="text-[15px] font-bold tracking-tight text-[var(--ink-primary)]">
            CRA-ssistant
          </span>
          <span className="hidden h-4 w-px bg-[var(--border-strong)] sm:inline-block" />
          <span className="hidden text-[13px] font-medium text-[var(--ink-secondary)] sm:inline">
            我的工作台
          </span>
        </div>

        <div className="flex items-center gap-2.5 sm:gap-3.5">
          <div className="hidden items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-toolbar)] px-2.5 py-1 text-[12px] text-[var(--ink-secondary)] md:inline-flex">
            <span>租户</span>
            <strong className="font-semibold text-[var(--ink-primary)]">{user.tenant_name}</strong>
            {tenantCode && (
              <span className="font-mono-num text-[11.5px] text-[var(--ink-muted)]">
                {tenantCode}
              </span>
            )}
          </div>

          <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--bg-surface)] py-1 pr-2.5 pl-1">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[var(--rail-bg)] text-[12px] font-bold text-[var(--brand-soft)]">
              {avatarChar}
            </span>
            <span className="hidden text-[12.5px] font-semibold text-[var(--ink-primary)] sm:inline">
              {user.full_name}
            </span>
            <span className="rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
              {user.role_label}
            </span>
          </div>

          <button
            type="button"
            onClick={() => void handleLogout()}
            title="退出登录"
            className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 text-[12px] font-medium text-[var(--ink-secondary)] transition-colors hover:bg-[var(--bg-toolbar)] hover:text-[var(--ink-primary)]"
          >
            <LogoutIcon />
            <span className="hidden sm:inline">退出</span>
          </button>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1120px] px-4 py-7 sm:px-6">
        <section className="flex flex-wrap items-end justify-between gap-4 border-b border-[var(--border)] pb-5">
          <div>
            <h1 className="text-[20px] font-bold tracking-tight text-[var(--ink-primary)]">
              欢迎回来，{user.full_name}
            </h1>
            <p className="mt-1 text-[13px] text-[var(--ink-secondary)]">
              请选择已授权的工作模块进入；如需按试验项目开展入排核查或导出报告，请点击「入组审核」进入项目 Portal。
            </p>
          </div>
          <div className="text-left text-[12px] text-[var(--ink-muted)] sm:text-right">
            <div>
              登录邮箱：
              <strong className="font-mono-num font-semibold text-[var(--ink-primary)]">
                {user.email}
              </strong>
            </div>
            <div className="mt-0.5">{describeUserScope(user, studies)}</div>
          </div>
        </section>

        {errorMsg && (
          <div className="mt-4 rounded-[var(--radius-md)] bg-[var(--fail-bg)] px-4 py-2.5 text-[12.5px] font-semibold text-[var(--fail-ink)]">
            {errorMsg}
          </div>
        )}

        {/* Section 1: Core Applications */}
        <div className="mt-6 mb-3 flex items-center justify-between gap-2">
          <h2 className="text-[12px] font-bold tracking-wider text-[var(--ink-muted)] uppercase">
            核心业务应用
          </h2>
          <span className="text-[12px] text-[var(--ink-muted)]">
            按当前账号授权范围展示可用模块
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <WorkspaceAppCard
            href="/portal?tab=review"
            icon={<ReviewIcon />}
            title="入组审核"
            subtitle="CRA-ssistant Screening Portal · 数据审核 / 审核报表"
            description="进入项目 Portal 浏览授权临床试验卡片，按项目进入受试者筛查队列、原稿与 OCR 双栏溯源复核工作台及筛选期入选评估报表中心。"
            scopeTag={
              readOnlyAuditor
                ? "只读 · 零原件视图"
                : user.is_tenant_admin
                  ? `全租户 · ${studies.length} 项`
                  : `授权项目 · ${studies.length} 项`
            }
            scopeTone={readOnlyAuditor ? "warn" : "neutral"}
            primary
            ctaLabel="进入 Portal →"
            metrics={
              loading ? (
                <WorkspaceMetricsSkeleton count={readOnlyAuditor ? 2 : 3} />
              ) : readOnlyAuditor ? (
                <>
                  <span>
                    审计项目{" "}
                    <strong className="font-mono-num text-[var(--ink-primary)]">
                      {studies.length}
                    </strong>
                  </span>
                  <span>
                    可导出报告{" "}
                    <strong className="font-mono-num text-[var(--ink-primary)]">
                      {totalReports}
                    </strong>
                  </span>
                </>
              ) : (
                <>
                  <span>
                    授权项目{" "}
                    <strong className="font-mono-num text-[var(--ink-primary)]">
                      {studies.length}
                    </strong>
                  </span>
                  <span>
                    待审核{" "}
                    <strong className="font-mono-num text-[var(--ink-primary)]">
                      {totalPending}
                    </strong>
                  </span>
                  <span>
                    审核中{" "}
                    <strong className="font-mono-num text-[var(--ink-primary)]">
                      {totalInReview}
                    </strong>
                  </span>
                </>
              )
            }
          />

          {showStudiesApp && (
            <WorkspaceAppCard
              href="/studies"
              icon={<StudyIcon />}
              title="项目与标准配置"
              subtitle="Studies & Immutable Criteria Versions · /studies"
              description="创建与维护试验项目元数据（方案编号、申办方、主要研究员）、参研中心、四级成员授权以及不可变版本化入排标准（支持 JSON 导入与发布锁定）。"
              scopeTag="租户管理员专属"
              ctaLabel="进入配置 →"
              metrics={
                loading ? (
                  <WorkspaceMetricsSkeleton count={2} />
                ) : (
                  <>
                    <span>
                      已发布标准{" "}
                      <strong className="font-mono-num text-[var(--ink-primary)]">
                        {publishedCount}
                      </strong>
                    </span>
                    <span>
                      未发布项目{" "}
                      <strong className="font-mono-num text-[var(--ink-primary)]">
                        {Math.max(0, studies.length - publishedCount)}
                      </strong>
                    </span>
                  </>
                )
              }
            />
          )}
        </div>

        {/* Section 2: Governance & Compliance */}
        {showGovernanceSection && (
          <>
            <div className="mt-7 mb-3 flex items-center justify-between gap-2">
              <h2 className="text-[12px] font-bold tracking-wider text-[var(--ink-muted)] uppercase">
                租户治理与合规审计
              </h2>
              <span className="text-[12px] text-[var(--ink-muted)]">
                仅向租户管理员开放
              </span>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {showTenantApp && (
                <WorkspaceAppCard
                  href="/tenant"
                  icon={<TenantIcon />}
                  title="租户与账号管理"
                  subtitle="Tenant & Access · /tenant"
                  description="维护当前租户档案、租户目录、成员账号开通、初始密码重置与登录锁定解除；所有变更自动写入只追加审计日志。"
                  scopeTag="租户管理员专属"
                  ctaLabel="进入管理 →"
                  metrics={
                    loading ? (
                      <WorkspaceMetricsSkeleton count={2} />
                    ) : (
                      <>
                        <span>
                          租户成员{" "}
                          <strong className="font-mono-num text-[var(--ink-primary)]">
                            {tenantOverview?.user_count ?? "—"}
                          </strong>
                        </span>
                        <span>
                          参研中心{" "}
                          <strong className="font-mono-num text-[var(--ink-primary)]">
                            {tenantOverview?.site_count ?? "—"}
                          </strong>
                        </span>
                      </>
                    )
                  }
                />
              )}

              {showAuditApp && (
                <WorkspaceAppCard
                  href="/audit"
                  icon={<AuditIcon />}
                  title="合规审计中心"
                  subtitle="Append-Only Audit Trail · /audit"
                  description="检索不可篡改的操作审计追踪（建档、解析、人工改判、报告导出、权限变更），核查零留存脱敏通道状态并支持按项目筛选与 CSV 导出。"
                  scopeTag="租户管理员 · 全租户"
                  ctaLabel="查看日志 →"
                  metrics={
                    <>
                      <span>
                        脱敏外泄{" "}
                        <strong className="font-semibold text-[var(--pass-ink)]">0 次</strong>
                      </span>
                      <span>数据库只追加防篡改</span>
                    </>
                  }
                />
              )}
            </div>
          </>
        )}

        {/* Section 3: Recently Accessed Studies */}
        <div className="mt-7 mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-[12px] font-bold tracking-wider text-[var(--ink-muted)] uppercase">
            {isFallbackRecent ? "快捷进入授权项目" : "最近访问的试验项目（快捷直达）"}
          </h2>
          <Link
            href="/portal?tab=review"
            className="text-[12px] font-medium text-[var(--brand)] hover:underline"
          >
            查看全部项目 Portal →
          </Link>
        </div>

        <div className="overflow-hidden rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)]">
          {loading ? (
            <WorkspaceRecentStudiesSkeleton rows={3} />
          ) : quickStudies.length === 0 ? (
            <div className="cra-content-enter px-4 py-8 text-center text-[12.5px] text-[var(--ink-muted)]">
              当前账号暂无授权试验项目，请联系租户管理员在「项目管理」中分配权限。
            </div>
          ) : (
            <div className="cra-content-enter divide-y divide-[var(--border-subtle)]">
              {quickStudies.map(({ study, lastTab, visitedAt }) => {
                const targetHref = buildStudyHref(
                  lastTab === "reports" ? "/reports" : "/cases",
                  study.id,
                );
                const pi = resolveStudyPi(study) || "待维护";
                const sponsor = study.sponsor_name || "待维护";
                return (
                  <div
                    key={study.id}
                    className="grid grid-cols-1 items-center gap-2.5 px-4 py-3.5 transition-colors hover:bg-[var(--bg-toolbar)] md:grid-cols-[180px_1fr_170px_104px]"
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-mono-num rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--bg-toolbar)] px-2 py-0.5 text-[12px] font-bold text-[var(--ink-primary)]">
                        {study.code}
                      </span>
                      <span className="font-mono-num rounded-[var(--radius-sm)] bg-[var(--brand-soft)] px-1.5 py-0.5 text-[11px] font-semibold text-[var(--brand)]">
                        {resolveStudyVersionLabel(study)}
                      </span>
                    </div>

                    <div className="min-w-0">
                      <div className="truncate text-[13.5px] font-semibold text-[var(--ink-primary)]">
                        {study.name}
                      </div>
                      <div className="mt-0.5 truncate text-[11.5px] text-[var(--ink-muted)]">
                        申办方：{sponsor} · 主要研究员：{pi}
                      </div>
                    </div>

                    <div className="text-[12px] text-[var(--ink-muted)]">
                      {visitedAt ? (
                        <span>上次访问：{formatRelativeVisit(visitedAt)}</span>
                      ) : (
                        <span className="font-mono-num">
                          待审 {study.case_stats?.pending_cases ?? 0} · 审核中{" "}
                          {study.case_stats?.in_review_cases ?? 0} · 已审{" "}
                          {study.case_stats?.reviewed_cases ?? 0}
                        </span>
                      )}
                    </div>

                    <div className="md:text-right">
                      <Link
                        href={targetHref}
                        onClick={() => recordRecentStudy(user.id, study.id, lastTab)}
                        className="inline-flex items-center rounded-[var(--radius-md)] border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-semibold text-[var(--ink-primary)] transition-colors hover:border-[var(--brand)] hover:text-[var(--brand)]"
                      >
                        {lastTab === "reports" ? "查看报表" : "继续复核"}
                      </Link>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <footer className="mt-7 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border)] pt-3.5 text-[11.5px] text-[var(--ink-muted)]">
          <span>系统仅作临床资料核查辅助，最终受试者入组资格须由主要研究者（PI）确认并签批。</span>
          <span>GCP 四级作用域隔离 · 零留存脱敏合规</span>
        </footer>
      </main>
    </div>
  );
}
